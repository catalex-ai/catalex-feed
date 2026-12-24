// X's pages as they are since the late-2026 redesign (no data-testid, no <time>), in a real Chrome.
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import { SITES, xPostTime, xNewsUrl } from "../sites.mjs";
import { evalFields, followButtons, xNews, xTrends, xPostOf, xPosts, trimReplyBox } from "../capture.mjs";

const post = ({ id, who = "ada", name = "Ada L", text = "Hello agents", label = "162 replies, 421 reposts, 2100 likes, 5088 bookmarks", quoted = "", more = "", foot = "", at = "12h" }) => `
  <div role="article" data-href="/${who}/status/${id}"><a aria-hidden="true" href="/${who}/status/${id}"></a>
  <article><a href="/${who}"><img alt="@${who}"></a><a href="/${who}"><div dir="auto">${name}</div></a><a href="/${who}"><span dir="ltr">@${who}</span></a>
    ${at ? `<a href="/${who}/status/${id}">${at}</a>` : ""}
    <div dir="auto" lang="en"><span>${text}</span>${more}</div>${quoted}
    <div><div role="group" ${label ? `aria-label="${label}"` : ""}><div data-engagement-action="reply"><button>1</button></div><div data-engagement-action="like"><button><span>2.1K</span></button></div></div></div>
    ${foot}</article></div>`;
const quote = `<div data-slot="embedded-tweet-frame" data-href="/bob/status/2133911946860601639"><a aria-hidden="true" href="/bob/status/2133911946860601639"></a>
  <article><div dir="auto">Bob</div><span dir="ltr">@bob</span><div dir="auto" lang="en">Quoted words</div></article></div>`;
const ad = post({ id: 1, who: "brand", text: "Buy", at: "" }).replaceAll(/<a aria-hidden[^>]*><\/a>/g, "");
const ID = "2135500112646263200";
let browser, page;
before(async () => { browser = await chromium.launch({ channel: "chrome", headless: true }); page = await browser.newPage(); });
after(() => browser.close());
const show = html => page.setContent(`<base href="https://x.com/">${html}`);
const first = () => page.locator(SITES.x.listItems).first();
const read = async () => evalFields(first(), SITES.x.fields);

test("a post's author, text, time and exact counts", async () => {
  await show(`<main>${post({ id: ID, more: ' <button type="button">Show more</button>' })}</main>`);
  assert.deepEqual(await read(), { author: "Ada L", handle: "@ada", text: "Hello agents", time: "2026-12-22T22:17:57.185Z",
    views: null, likes: "2100", reposts: "421", comments: "162", bookmarks: "5088", quotes: null, followers: null });
  assert.equal(await first().evaluate(SITES.x.permalink), `https://x.com/ada/status/${ID}`);
});

test("a quoted post is part of the post, not a post of its own, and never lends it its text", async () => {
  await show(`<main>${post({ id: ID, quoted: quote })}</main>`);
  assert.equal(await page.locator(SITES.x.listItems).count(), 1);
  const f = await read();
  assert.deepEqual([f.author, f.text], ["Ada L", "Hello agents"]);
  assert.equal(await first().evaluate(SITES.x.permalink), `https://x.com/ada/status/${ID}`);
});

test("ads are left out", async () => {
  await show(`<main>${ad}${post({ id: ID })}</main>`);
  assert.equal(await page.locator(SITES.x.listItems).count(), 1);
});

test("a count X leaves out is zero for likes, unknown for saves and views", async () => {
  await show(`<main>${post({ id: ID, label: "1 reply, 3 likes" })}</main>`);
  const f = await read();
  assert.deepEqual([f.comments, f.likes, f.reposts, f.bookmarks, f.views], ["1", "3", "0", null, null]);
});

test("a post's own page: views, the right post when it answers another, and no reply box in the shot", async () => {
  const box = '<div id="box">Post your reply</div>';
  await show(`<main>${post({ id: "2135000000000000000", who: "parent" })}${post({ id: ID, label: "2 likes, 802,884 views", foot: box })}${post({ id: "2135600000000000000", who: "fan" })}</main>`);
  const { index, el } = await xPostOf(page, `https://x.com/ada/status/${ID}?s=20`);
  assert.equal(index, 1);
  assert.equal((await evalFields(el, SITES.x.fields)).views, "802,884");
  await trimReplyBox(el);
  assert.equal(await page.locator("#box").isVisible(), false);
  assert.equal(await el.locator('[data-engagement-action="like"]').isVisible(), true);
});

test("only the profile's own follow button counts, not the suggested accounts'", async () => {
  const b = (l, t) => `<button aria-label="${l}">${t}</button>`;
  await show(`<main>${b("Unfollow @Ada", "Following")}${b("Follow @adaline", "Follow")}${b("Follow @bob", "Follow")}</main>`);
  let f = followButtons.x(page, "ada");
  assert.deepEqual([await f.done.count(), await f.btn.count()], [1, 0]);
  f = followButtons.x(page, "bob");
  assert.deepEqual([await f.done.count(), await f.btn.count()], [0, 1]);
});

test("today's news and trends, without promoted ones", async () => {
  const trend = (q, src) => `<div role="link" data-href="/search?q=${encodeURIComponent(q)}&amp;src=${src}&amp;vertical=trends">x</div>`;
  await show(`<aside><section><h2>Today’s News</h2><a href="/i/trending/2135929297600962628"><div>Big AI story</div><div>11h ago · News · 58.6K posts</div></a></section>
    ${trend("Buy this", "promoted_trend_click")}${trend("#Agents", "trend_click")}</aside>`);
  assert.deepEqual((await xNews(page)).map(({ el, ...n }) => n), [{ url: "https://x.com/i/trending/2135929297600962628", title: "Big AI story",
    text: "Big AI story\n11h ago · News · 58.6K posts", posts: 58600 }]);
  assert.deepEqual(await xTrends(page), ["#Agents"]);
});

test("a post's time comes from its id; news links are told from others", () => {
  assert.equal(xPostTime(ID), "2026-12-22T22:17:57.185Z");
  assert.equal(xPostTime("nope"), null);
  assert.equal(xNewsUrl("/i/trending/21"), "https://x.com/i/trending/21");
  assert.equal(xNewsUrl("/i/premium_sign_up"), null);
});

test("a repost is read as the post inside it, once", async () => {
  await show(`<main><article><a href="/cy">Cy reposted</a>${post({ id: ID, quoted: quote })}</article></main>`);
  assert.equal(await page.locator(SITES.x.listItems).count(), 1);
  assert.equal((await read()).handle, "@ada");
  assert.equal(await first().evaluate(SITES.x.permalink), `https://x.com/ada/status/${ID}`);
});

test("an edited post links its date to its history: same post, same time", async () => {
  await show(`<main>${post({ id: ID }).replace(`href="/ada/status/${ID}">12h`, `href="/ada/status/${ID}/history">Last edited 2:45 AM`)}</main>`);
  assert.equal((await read()).time, "2026-12-22T22:17:57.185Z");
  assert.equal(await first().evaluate(SITES.x.permalink), `https://x.com/ada/status/${ID}`);
});

test("ads that carry a post link are left out too, among posts and replies", async () => {
  const photo = `<a href="/brand/status/2135400000000000000/photo/1">pic</a>`;
  await show(`<main>${post({ id: ID })}${ad.replace("</article>", photo + "</article>")}${post({ id: "2135400000000000000", who: "brand", at: "Ad" })}${post({ id: "2135600000000000000", who: "fan" })}</main>`);
  assert.deepEqual((await xPosts(page)).map(p => p.url), [`https://x.com/ada/status/${ID}`, "https://x.com/fan/status/2135600000000000000"]);
});
