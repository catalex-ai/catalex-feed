import { test } from "node:test";
import assert from "node:assert/strict";
import { deflateSync } from "node:zlib";
import { parseCount, SITES, rateLimitSignal, replyLikes, trendTag, median, igCode } from "../sites.mjs";
import { shotIsUsable } from "../capture.mjs";

test("parseCount", () => {
  assert.equal(parseCount("1.2M"), 1200000);
  assert.equal(parseCount("12K"), 12000);
  assert.equal(parseCount("3,401"), 3401);
  assert.equal(parseCount("1.5万"), null);
  assert.equal(parseCount(""), null);
});

test("SITES has every platform", () => {
  for (const p of ["x", "linkedin", "instagram", "reddit", "substack", "web"]) {
    assert.ok(SITES[p].item && SITES[p].fields && SITES[p].listItems, p);
  }
});

function crc32(buf) {
  let c, crc = ~0;
  for (const b of buf) { c = (crc ^ b) & 0xff; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; crc = (crc >>> 8) ^ c; }
  return ~crc >>> 0;
}
function chunk(type, data) {
  const len = Buffer.alloc(4); len.writeUInt32BE(data.length);
  const td = Buffer.concat([Buffer.from(type), data]);
  const crc = Buffer.alloc(4); crc.writeUInt32BE(crc32(td));
  return Buffer.concat([len, td, crc]);
}
function png(w, h, pix, filt = () => 0) {
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2;
  const stride = w * 3, raw = Buffer.alloc((stride + 1) * h);
  const px = (x, y, c) => (x < 0 || y < 0 ? 0 : pix(x, y)[c]);
  for (let y = 0; y < h; y++) {
    const f = filt(y); raw[y * (stride + 1)] = f;
    for (let x = 0; x < w; x++) for (let c = 0; c < 3; c++) {
      const v = px(x, y, c), a = px(x - 1, y, c), b = px(x, y - 1, c), cc = px(x - 1, y - 1, c);
      let pr = 0;
      if (f === 1) pr = a; else if (f === 2) pr = b; else if (f === 3) pr = (a + b) >> 1;
      else if (f === 4) { const p = a + b - cc, pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - cc); pr = pa <= pb && pa <= pc ? a : pb <= pc ? b : cc; }
      raw[y * (stride + 1) + 1 + x * 3 + c] = (v - pr) & 255;
    }
  }
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", ihdr), chunk("IDAT", deflateSync(raw)), chunk("IEND", Buffer.alloc(0))]);
}

test("shotIsUsable rejects white and tiny, accepts busy", () => {
  assert.equal(shotIsUsable(png(200, 200, () => [255, 255, 255])), false);
  assert.equal(shotIsUsable(Buffer.alloc(2048, 1)), false);
  const busy = png(400, 300, (x, y) => [(x * 7 + y * 13) & 255, (x * y) & 255, (x ^ y) & 255]);
  assert.ok(busy.length > 8192);
  assert.equal(shotIsUsable(busy), true);
});

test("shotIsUsable: big nearly-uniform PNG is rejected by the 97% rule", () => {
  // 98% of pixels one colour, noisy 2% so the file is over 8 KB
  const big = png(800, 800, (x, y) => (y < 16 ? [(x * 37 + y * 91) & 255, (x * 13) & 255, (y * 7 + x) & 255] : [250, 250, 250]));
  assert.ok(big.length > 8192, "fixture size " + big.length);
  assert.equal(shotIsUsable(big), false);
});

test("shotIsUsable: filter types 1-4 decode correctly", () => {
  const h = (x, y, c) => (Math.imul(x * 73856093 ^ y * 19349663 ^ c * 83492791, 2654435761) >>> 13) & 255;
  const pix = (x, y) => [h(x, y, 0), h(x, y, 1), h(x, y, 2)];
  for (const f of [1, 2, 3, 4]) {
    const b = png(400, 300, pix, () => f);
    assert.ok(b.length > 8192);
    assert.equal(shotIsUsable(b), true, "filter " + f);
  }
  assert.equal(shotIsUsable(png(400, 300, pix, y => 1 + (y % 4))), true);
  // a uniform image written with filters must still be rejected (proves unfiltering is right)
  assert.equal(shotIsUsable(png(400, 300, () => [9, 9, 9], y => 1 + (y % 4))), false);
});

test("reddit reads search result rows as well as shreddit-post", () => {
  const R = SITES.reddit;
  assert.match(R.listItems, /search-post-unit/);
  const link = { href: "https://www.reddit.com/r/ClaudeAI/comments/1y/x/", innerText: "Claude Code tips" };
  const row = {
    tagName: "DIV", getAttribute: () => null, innerText: "r/ClaudeAI\n·\n8h ago\nClaude Code tips\n7K votes·214 comments",
    querySelector: sel => (sel.includes("post-title") || sel.includes("/comments/") ? link
      : sel === "faceplate-timeago" ? { getAttribute: () => "2026-11-28T04:52:09Z" } : null),
  };
  assert.equal(R.permalink(row), link.href);
  assert.equal(R.fields.text(row), "Claude Code tips");
  assert.equal(R.fields.likes(row), "7K");
  assert.equal(R.fields.comments(row), "214");
  assert.equal(R.fields.time(row), "2026-11-28T04:52:09Z");
  const post = { tagName: "SHREDDIT-POST", getAttribute: a => ({ score: "12", permalink: "/r/a/comments/2/y/" })[a] ?? null };
  assert.equal(R.fields.likes(post), "12");
  assert.equal(R.permalink(post), "https://www.reddit.com/r/a/comments/2/y/");
});

test("linkedin permalink: from attributes, links, or the post id in a search result's markup", () => {
  const P = SITES.linkedin.permalink;
  const el = (attrs = {}, html = "", link = null) => ({
    getAttribute: k => attrs[k] ?? null, outerHTML: html,
    querySelector: () => (link ? { href: link } : null),
  });
  assert.equal(P(el({ "data-urn": "urn:li:activity:111" })), "https://www.linkedin.com/feed/update/urn:li:activity:111/");
  assert.equal(P(el({ "data-chameleon-result-urn": "urn:li:activity:222" })), "https://www.linkedin.com/feed/update/urn:li:activity:222/");
  assert.equal(P(el({}, "", "https://www.linkedin.com/posts/someone_abc-123?utm=x")), "https://www.linkedin.com/posts/someone_abc-123");
  assert.equal(P(el({}, '<div data-x="urn:li:ugcPost:333">')), "https://www.linkedin.com/feed/update/urn:li:ugcPost:333/");
  assert.equal(P(el({}, "<div>no post here</div>")), null);
  assert.ok(SITES.linkedin.newsItems.includes("/news/story/"));
});

test("xHandleOf: only plain X profile URLs can be followed", async () => {
  const { xHandleOf } = await import("../capture.mjs");
  assert.equal(xHandleOf("https://x.com/DemisHassabis"), "demishassabis");
  assert.equal(xHandleOf("https://twitter.com/sama/"), "sama");
  assert.equal(xHandleOf("https://x.com/sama/status/1"), null);
  assert.equal(xHandleOf("https://x.com/home"), null);
  assert.equal(xHandleOf("https://x.com/search?q=ai"), null);
  assert.equal(xHandleOf("https://www.linkedin.com/in/someone"), null);
  assert.equal(xHandleOf("not a url"), null);
});

test("handleOf: Instagram profiles can be followed, posts and pages can't", async () => {
  const { handleOf } = await import("../capture.mjs");
  assert.equal(handleOf("instagram", "https://www.instagram.com/openai/"), "openai");
  assert.equal(handleOf("instagram", "https://instagram.com/the.rundown.ai"), "the.rundown.ai");
  assert.equal(handleOf("instagram", "https://www.instagram.com/reel/ABC123/"), null);
  assert.equal(handleOf("instagram", "https://www.instagram.com/explore/"), null);
  assert.equal(handleOf("instagram", "https://x.com/openai"), null);
  assert.equal(handleOf("x", "https://x.com/openai"), "openai");
  assert.equal(handleOf("linkedin", "https://www.linkedin.com/in/someone"), null);
});

test("xNewsUrl: a Today's News entry's id becomes its story page", async () => {
  const { xNewsUrl } = await import("../capture.mjs");
  assert.equal(xNewsUrl("news_sidebar_article_QWlUcmVuZDoyMTI3MzgzNjIxNzQ5MTIxMDQ3"), "https://x.com/i/trending/2127383621749121047");
  assert.equal(xNewsUrl("news_sidebar"), null);
  assert.equal(xNewsUrl("news_sidebar_article_" + Buffer.from("Other:1").toString("base64")), null);
});

test("handleOf: subreddits and Substack writers can be followed", async () => {
  const { handleOf } = await import("../capture.mjs");
  assert.equal(handleOf("reddit", "https://www.reddit.com/r/LocalLLaMA/"), "localllama");
  assert.equal(handleOf("reddit", "https://www.reddit.com/r/LocalLLaMA/comments/abc/x/"), null);
  assert.equal(handleOf("reddit", "https://www.reddit.com/user/someone/"), null);
  assert.equal(handleOf("substack", "https://substack.com/@simonw"), "simonw");
  assert.equal(handleOf("substack", "https://simonw.substack.com/"), null);
  assert.equal(handleOf("substack", "https://substack.com/@simonw/note/c-1"), null);
});

test("rate-limit signals", () => {
  assert.equal(rateLimitSignal("x", { status: 429 }), "HTTP 429");
  assert.equal(rateLimitSignal("linkedin", { status: 999 }), "HTTP 999");
  assert.equal(rateLimitSignal("x", { status: 200, text: "Sorry, you are rate limited. Please wait." }), "rate limited message");
  assert.equal(rateLimitSignal("instagram", { url: "https://www.instagram.com/challenge/?next=/" }), "checkpoint");
  assert.equal(rateLimitSignal("instagram", { text: "Please wait a few minutes before you try again." }), "try again later");
  assert.equal(rateLimitSignal("x", { status: 200, text: "A normal post about rate limits in APIs" }), null);
  assert.equal(rateLimitSignal("reddit", { status: 200, text: "r/LocalLLaMA" }), null);
});

test("reply likes, trend tags, medians and Instagram codes", () => {
  assert.equal(replyLikes("x", { likeButton: "1.2K" }), 1200);
  assert.equal(replyLikes("x", { likeButton: "0" }), 0);
  assert.equal(replyLikes("x", { text: "no button" }), null);
  assert.equal(replyLikes("instagram", { text: "sam\nthis is wild\n3d\n1,204 likes\nReply" }), 1204);
  assert.equal(replyLikes("linkedin", { text: "Great point · 56 reactions" }), 56);
  assert.equal(replyLikes("reddit", { score: "812" }), 812);
  assert.equal(replyLikes("instagram", { text: "nice" }), null);
  assert.equal(trendTag("x-news", 3, "2026-12-01T10:22:00Z"), "x-news:3:2026-12-01T10");
  assert.equal(trendTag("Bad List", 3), null);
  assert.equal(trendTag("x-news", 0), null);
  assert.equal(median([5, null, 1, 3]), 3);
  assert.equal(median([1, 2, 3, 4]), 3);
  assert.equal(median([]), null);
  assert.equal(igCode("https://www.instagram.com/reel/DAbc_12-x/"), "DAbc_12-x");
  assert.equal(igCode("https://www.instagram.com/someone/reel/DAbc/"), "DAbc");
  assert.equal(igCode("https://www.instagram.com/p/C8xYz/?img_index=1"), "C8xYz");
  assert.equal(igCode("https://www.instagram.com/someone/"), null);
});
