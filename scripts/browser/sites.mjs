// Per-platform selectors. Field values: a CSS selector (innerText of the first match),
// or a function (el) => string|null that runs INSIDE the page (must be self-contained).
export function parseCount(s) {
  if (s == null) return null;
  const m = String(s).trim().replace(/,/g, "").match(/^(\d+(?:\.\d+)?)\s*([KkMmBb])?$/);
  if (!m) return null;
  const mult = { k: 1e3, m: 1e6, b: 1e9 }[(m[2] || "").toLowerCase()] || 1;
  return Math.round(parseFloat(m[1]) * mult);
}

const txt = (el, sel) => { const n = el.querySelector(sel); return n ? n.innerText.trim() : null; };

export const SITES = {
  x: {
    // X's late-2026 redesign: no data-testid and no <time>. What holds a post is its action bar
    // ([data-engagement-action]) and its status link; a quoted post is an <article> inside the
    // <article> with neither, and an ad has no dated status link. A repost is an <article> around the whole post: the inner one counts. `own` below keeps a quoted post's parts out.
    item: 'article:has([data-engagement-action="like"]):has(a[href*="/status/"]):not(:has(article [data-engagement-action="like"]))',
    listItems: 'article:has([data-engagement-action="like"]):has(a[href*="/status/"]):not(:has(article [data-engagement-action="like"]))',
    fields: {
      author: el => { const own = n => n.closest("article") === el; const n = [...el.querySelectorAll('a[href^="/"] [dir="auto"]')].find(x => own(x) && x.innerText.trim()); return n ? n.innerText.trim() : null; },
      handle: el => { const own = n => n.closest("article") === el; const n = [...el.querySelectorAll('a [dir="ltr"]')].find(x => own(x) && /^@\w+$/.test(x.innerText.trim())); return n ? n.innerText.trim() : null; },
      text: el => { const n = [...el.querySelectorAll('[dir="auto"][lang]')].find(x => x.closest("article") === el); return n ? n.innerText.replace(/\s*Show more\s*$/, "").trim() : null; },
      // the page shows "12h" or a date; the exact time is in the post's id (see xPostTime)
      time: el => { const a = [...el.querySelectorAll('a[href*="/status/"]')].find(x => x.closest("article") === el && /\/status\/\d+(\/history)?$/.test(x.pathname) && x.innerText.trim()); return a ? new Date(Number((BigInt(a.pathname.match(/\/status\/(\d+)/)[1]) >> 22n) + 1288834974657n)).toISOString() : null; },
      // The action bar's label has the exact numbers: "162 replies, 421 reposts, 2100 likes, 5088 bookmarks,
      // 802884 views" (views on the post's own page only). It leaves out a zero, and a count X hides:
      // for replies, reposts and likes that is a zero; for saves and views it is unknown.
      views: el => { const g = el.querySelector('[role="group"][aria-label*="view"]'); const m = g && g.getAttribute("aria-label").match(/([\d,.]+) views?\b/); if (m) return m[1]; const a = el.querySelector('a[href$="/analytics"]'); const t = a && a.innerText.match(/[\d.,]+[KMB]?/); return t ? t[0] : null; },
      likes: el => { const b = el.querySelector('[data-engagement-action="like"]'); const g = b && b.closest('[role="group"]'); const m = g && (g.getAttribute("aria-label") || "").match(/([\d,.]+) likes?\b/); return m ? m[1] : b ? "0" : null; },
      reposts: el => { const b = el.querySelector('[data-engagement-action="like"]'); const g = b && b.closest('[role="group"]'); const m = g && (g.getAttribute("aria-label") || "").match(/([\d,.]+) reposts?\b/); return m ? m[1] : b ? "0" : null; },
      comments: el => { const b = el.querySelector('[data-engagement-action="like"]'); const g = b && b.closest('[role="group"]'); const m = g && (g.getAttribute("aria-label") || "").match(/([\d,.]+) repl(?:y|ies)\b/); return m ? m[1] : b ? "0" : null; },
      bookmarks: el => { const b = el.querySelector('[data-engagement-action="like"]'); const g = b && b.closest('[role="group"]'); const m = g && (g.getAttribute("aria-label") || "").match(/([\d,.]+) bookmarks?\b/); return m ? m[1] : null; },
      // quotes: X links to them without a number now; read one if it comes back, never assume zero
      quotes: el => { const a = el.querySelector('a[href$="/quotes"]'); const m = a && a.innerText.match(/[\d.,]+\s?[KMB]?/); return m ? m[0].replace(/\s/g, "") : null; },
      followers: null,
    },
    permalink: el => { const a = [...el.querySelectorAll('a[href*="/status/"]')].find(x => x.closest("article") === el && /\/status\/\d+(\/history)?$/.test(x.pathname) && x.innerText.trim() && !/^(Ad|Promoted)$/.test(x.innerText.trim())); return a ? a.href.replace(/(\/status\/\d+).*$/, "$1") : null; },
    replies: 'article:has([data-engagement-action="like"]):has(a[href*="/status/"]):not(:has(article [data-engagement-action="like"]))',
  },
  linkedin: {
    // LinkedIn now renders obfuscated classes; data-view-name and role="listitem" are the stable hooks.
    // The feed itself is never a source (only search results and the news panel are); the same post
    // markup shows on a post's own page and in content search results.
    item: 'div[role="listitem"]:has([data-view-name="feed-full-update"]), div.feed-shared-update-v2, div[data-urn^="urn:li:activity"]',
    listItems: 'div[role="listitem"]:has([data-view-name="feed-full-update"]), div.feed-shared-update-v2, div[data-urn^="urn:li:activity"], div[data-chameleon-result-urn*="urn:li:activity"], li.reusable-search__result-container:has(.feed-shared-update-v2)',
    // the right-hand "LinkedIn News" panel next to the feed: story links only, never the feed's posts
    newsItems: 'aside a[href*="/news/story/"]',
    fields: {
      author: el => { const a = el.querySelector('[data-view-name="feed-actor"]:not(:empty)') ; const t = a && a.innerText.split("\n").map(x => x.trim()).filter(Boolean)[0]; return t || (el.querySelector(".update-components-actor__title span[aria-hidden='true']") || {}).innerText || null; },
      handle: el => { const a = el.querySelector('a[href*="/in/"], a[href*="/company/"]'); const m = a && a.href.match(/\/(in|company)\/([^/?]+)/); return m ? decodeURIComponent(m[2]) : null; },
      text: el => { const p = el.querySelector('[data-view-name="feed-commentary"], .update-components-text'); return p ? p.innerText.trim() : null; },
      time: el => { const m = el.innerText.split("\n").map(x => x.trim()).find(l => /^\d+\s?(s|m|h|d|w|mo|yr)\b/.test(l)); return m ? m.split(/\s|•/)[0] : null; },
      views: null,
      likes: el => { const n = el.querySelector(".social-details-social-counts__reactions-count"); if (n) return n.innerText.trim(); const m = el.innerText.match(/^([\d,.]+[KM]?)\s*$/m); return m ? m[1] : null; },
      reposts: el => { const m = el.innerText.match(/([\d,.]+[KM]?)\s+reposts?/i); return m ? m[1] : null; },
      comments: el => { const m = el.innerText.match(/([\d,.]+[KM]?)\s+comments?/i); return m ? m[1] : null; },
      followers: null,
    },
    // A post's id (urn:li:activity:123) sits in an attribute on feed and search markup; search results
    // show no link to the post, so fall back to the first post id anywhere in the result's markup.
    permalink: el => {
      const re = /urn:li:(?:activity|ugcPost|share):\d+/;
      for (const k of ["data-urn", "data-chameleon-result-urn", "data-id"]) { const m = (el.getAttribute(k) || "").match(re); if (m) return `https://www.linkedin.com/feed/update/${m[0]}/`; }
      const a = el.querySelector('a[href*="/posts/"], a[href*="/feed/update/"]'); if (a) return a.href.split("?")[0];
      const m = (el.outerHTML || "").match(re); return m ? `https://www.linkedin.com/feed/update/${m[0]}/` : null;
    },
    replies: "article.comments-comment-entity, [data-view-name='comment-container'], [data-view-name*='comment-item']",
  },
  instagram: {
    // reel/post page: the smallest block holding the video and its time stamp; profile page: the header
    item: "main div:has(video):has(time):not(:has(div:has(video):has(time))), header",
    listItems: 'a[href*="/reel/"], a[href*="/p/"]',
    fields: {
      author: null,
      handle: el => { const a = [...el.querySelectorAll("a[href^='/']")].find(x => /^\/[\w.]+\/$/.test(x.getAttribute("href"))); return a ? "@" + a.getAttribute("href").replace(/\//g, "") : null; },
      text: el => {
        if (el.tagName === "A") { const i = el.querySelector("img[alt]"); return i && i.alt.length > 15 ? i.alt : null; }
        const L = el.innerText.split("\n").map(x => x.trim()); const i = L.findIndex(x => /^\d+[smhdw]$/.test(x));
        return i >= 0 ? L.slice(i + 1).find(x => x && !/^(Reply|\d+ likes?)$/.test(x)) || null : null;
      },
      time: el => { const t = el.querySelector("time"); return t ? t.getAttribute("datetime") : null; },
      views: el => { if (el.tagName !== "A") return null; return el.innerText.split("\n").map(x => x.trim()).find(l => /^[\d.,]+[KM]?$/.test(l)) || null; },
      likes: el => { if (el.tagName === "A") return null; const c = el.innerText.split("\n").map(x => x.trim()).filter(l => /^[\d.,]+[KM]?$/.test(l)); return c[0] || null; },
      reposts: null,
      comments: el => { if (el.tagName === "A") return null; const c = el.innerText.split("\n").map(x => x.trim()).filter(l => /^[\d.,]+[KM]?$/.test(l)); return c[1] || null; },
      followers: null,
    },
    permalink: el => (el.tagName === "A" ? el.href : null),
    replies: "ul ul li, ul > div > li",
  },
  reddit: {
    // shreddit-post on subreddit and thread pages; search results are [data-testid="search-post-unit"] rows
    item: "shreddit-post",
    listItems: "shreddit-post, [data-testid='search-post-unit']",
    fields: {
      author: el => el.getAttribute("author"),
      handle: el => (el.getAttribute("author") ? "u/" + el.getAttribute("author") : null),
      text: el => {
        if (el.tagName !== "SHREDDIT-POST") { const t = el.querySelector("[data-testid='post-title']"); return t ? t.innerText.trim() : null; }
        return el.getAttribute("post-title") + "\n" + ((el.querySelector('[slot="text-body"]') || {}).innerText || "");
      },
      time: el => { if (el.tagName === "SHREDDIT-POST") return el.getAttribute("created-timestamp"); const t = el.querySelector("faceplate-timeago"); return t ? t.getAttribute("ts") : null; },
      views: null,
      likes: el => { if (el.tagName === "SHREDDIT-POST") return el.getAttribute("score"); const m = el.innerText.match(/([\d.,]+[KkMm]?)\s+votes?/); return m ? m[1] : null; },
      reposts: null,
      comments: el => { if (el.tagName === "SHREDDIT-POST") return el.getAttribute("comment-count"); const m = el.innerText.match(/([\d.,]+[KkMm]?)\s+comments?/); return m ? m[1] : null; },
      followers: null,
    },
    permalink: el => {
      if (el.tagName !== "SHREDDIT-POST") { const a = el.querySelector("a[data-testid='post-title'], a[href*='/comments/']"); return a ? a.href : null; }
      const p = el.getAttribute("permalink"); return p ? "https://www.reddit.com" + p : null;
    },
    replies: "shreddit-comment",
  },
  substack: {
    item: "div.post-preview, div[class*='feedItem'], div[class*='reader2-post-container'], div[class*='note']",
    listItems: "div.post-preview, div[class*='reader2-post-container'], div[class*='feedItem']",
    fields: {
      author: "a[href*='substack.com/@'], [class*='pub-name'], [class*='publication']",
      handle: null,
      text: "a[class*='title'], h2, h3, [class*='preview'], [class*='description']",
      time: el => { const t = el.querySelector("time"); return t ? t.getAttribute("datetime") : null; },
      views: null,
      likes: null, reposts: null, comments: null, followers: null,
    },
    permalink: el => { const a = el.querySelector("a[href*='/p/'], a[href*='/note/']"); return a ? a.href : null; },
    replies: "[class*='comment']",
  },
  web: {
    item: "article h1, main h1, h1",
    listItems: "article h1",
    fields: {
      author: "[rel='author'], [class*='byline'], [class*='author']",
      handle: null,
      text: "h1",
      time: el => { const t = document.querySelector("time"); return t ? t.getAttribute("datetime") || t.innerText : null; },
      views: null, likes: null, reposts: null, comments: null, followers: null,
    },
    permalink: () => location.href,
    replies: null,
  },
};

// When an X post was made, from its id: the milliseconds since X's epoch are its top bits.
export function xPostTime(id) {
  return /^\d{10,20}$/.test(String(id)) ? new Date(Number((BigInt(id) >> 22n) + 1288834974657n)).toISOString() : null;
}
// A "Today's News" story's page, from its link; null for any other link.
export function xNewsUrl(href) {
  const m = String(href || "").match(/^(?:https:\/\/x\.com)?\/i\/trending\/(\d+)(?:\?|$)/);
  return m ? `https://x.com/i/trending/${m[1]}` : null;
}

// ---- signals beyond the post's own counts -------------
// The likes on one reply, from its text: X's like button, Instagram's "12 likes", LinkedIn's
// "5 reactions", Reddit's score attribute. Null when the reply shows none.
export function replyLikes(platform, { text = "", likeButton = null, score = null } = {}) {
  if (platform === "x") return likeButton != null ? (parseCount(likeButton) ?? 0) : null;
  if (platform === "reddit") return score != null ? parseCount(score) : null;
  const m = String(text).match(/([\d.,]+\s?[KMB]?)\s+(?:likes?|reactions?)\b/i);
  return m ? parseCount(m[1].replace(/\s/g, "")) : null;
}

// One appearance on a platform's own trending list: "<list>:<position>:<UTC hour>". The hour lets the
// feed count how many separate checks a story stayed on a list.
export function trendTag(list, position, at = new Date().toISOString()) {
  if (!/^[a-z0-9-]+$/.test(String(list)) || !(position >= 1)) return null;
  return `${list}:${Math.floor(position)}:${String(at).slice(0, 13)}`;
}

// The middle of a list of numbers (nulls left out), or null.
export function median(xs) {
  const v = xs.filter(x => typeof x === "number" && isFinite(x)).sort((a, b) => a - b);
  if (!v.length) return null;
  const h = v.length >> 1;
  return v.length % 2 ? v[h] : Math.round((v[h - 1] + v[h]) / 2);
}

// An Instagram post's shortcode from its URL (/reel/<code>/ or /p/<code>/), or null.
export function igCode(url) {
  const m = String(url || "").match(/instagram\.com\/(?:[\w.]+\/)?(?:reel|reels|p)\/([\w-]+)/);
  return m ? m[1] : null;
}

// Rate-limit signals per platform (plan: research-feed gap analysis). Pure, so it can be tested.
// Returns a short reason, or null. A platform that shows one is left alone for the rest of the day.
export function rateLimitSignal(platform, { status, url = "", text = "" } = {}) {
  if (status === 429) return "HTTP 429";
  if (status === 999) return "HTTP 999";
  const t = String(text).slice(0, 6000);
  if (platform === "x" && /rate limit exceeded|you are rate limited/i.test(t)) return "rate limited message";
  if (platform === "instagram") {
    if (/\/challenge\//.test(url)) return "checkpoint";
    if (/please wait a few minutes before you try again|try again later/i.test(t)) return "try again later";
  }
  if (platform === "reddit" && /too many requests|you've been rate limited/i.test(t)) return "too many requests";
  if (platform === "substack" && /too many requests/i.test(t)) return "too many requests";
  if (platform === "linkedin" && /\/authwall/.test(url)) return "authwall";
  return null;
}
