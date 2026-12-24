/* Pure helpers for the feed page: escaping, links, brand marks and the version list.
   Loaded before feed.js in the page (as window.FeedUtil) and by node --test (as a CommonJS module). */
(function (root) {
"use strict";
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const PLAT = { x: "X", linkedin: "LinkedIn", instagram: "Instagram", reddit: "Reddit", substack: "Substack", web: "Web", rss: "RSS", newsletter: "Newsletter", github: "GitHub" };
const BRANDS = new Set(["x", "linkedin", "instagram", "reddit", "substack", "web"]);
const MARK_ICON = { rss: "i-rss", newsletter: "i-mail", github: "i-github" };
const own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
const icon = (id, label) => `<svg${label ? ` role="img" aria-label="${esc(label)}"` : ' aria-hidden="true"'}><use href="#${esc(id)}"/></svg>`;
const safeUrl = u => /^https?:\/\//i.test(String(u || "").trim()) ? String(u).trim() : ""; // never javascript: or data:
// Plain text, never markup: callers still esc() it.
const name = p => own(PLAT, p) ? PLAT[p] : (p ? String(p)[0].toUpperCase() + String(p).slice(1) : "");
// Brand marks come from the one sprite in index.html (b-x, b-linkedin, b-instagram, b-reddit, b-substack, b-web).
// Anything else (an agent-written platform value) gets the neutral web globe.
const brand = p => {
  const k = BRANDS.has(p) ? p : "web";
  return `<svg class="brand${k === "web" ? " web" : ""}" aria-hidden="true"><use href="#b-${esc(k)}"/></svg>`;
};
const markOf = p => BRANDS.has(p) ? brand(p) : own(MARK_ICON, p) ? icon(MARK_ICON[p]) : esc(name(p).slice(0, 2));

function when(at, now = new Date()) {
  const d = new Date(at); if (isNaN(d)) return "";
  const today = now.toDateString() === d.toDateString();
  return (today ? "Today" : d.toLocaleDateString("en-GB", { day: "numeric", month: "short" })) + " " + d.toTimeString().slice(0, 5);
}
// Why a version exists, as plain text.
function why(h) {
  if (h.reverted_from != null && Number.isInteger(+h.reverted_from)) return `Brought back version ${+h.reverted_from + 1}`;
  if (h.ask) return `Asked: “${h.ask}”`;
  if (h.instruction) return `Change: “${h.instruction}”`;
  if (h.style) return `Sound: “${h.style}”`;
  return "First version";
}
// The "Earlier versions" list, newest first. Every field from the history is escaped.
function versionsHtml(list) {
  return list.map((h, i) => ({ h: h || {}, i })).reverse().map(({ h, i }) =>
    `<li><button data-act="version" data-i="${i}" aria-pressed="false"><b>${esc(when(h.at))}${h.by ? ` · ${esc(h.by)}` : ""}${i === list.length - 1 ? " · now" : ""}</b><span>${esc(why(h))}</span></button></li>`).join("");
}

// ---------------------------------------------------------------- Markdown: marked -> DOMPurify
// Research backs and drafts are written by an agent, so the HTML is sanitised: a short tag list,
// http(s) links only (opened in a new tab), and only our own class names.
const TAGS = ["p", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "strong", "b", "em", "i", "del", "code", "pre",
  "blockquote", "ul", "ol", "li", "a", "span", "table", "thead", "tbody", "tr", "th", "td"];
const CLASSES = new Set(["cue", "label", "sec", "sec-what", "sec-why", "sec-say", "sec-more"]);
const SECTIONS = [[/what happened|the story|what's new/i, "sec-what"], [/why (it|this) matters|so what|why care/i, "sec-why"],
  [/people are saying|what people|reactions?|saying/i, "sec-say"], [/read more|more posts|sources|links/i, "sec-more"]];
const sectionOf = t => (SECTIONS.find(([re]) => re.test(t)) || [, ""])[1];
let hooked = null;
function hook(P) {
  if (hooked === P) return;
  hooked = P;
  P.addHook("afterSanitizeAttributes", n => {
    if (n.hasAttribute && n.hasAttribute("class")) {
      const keep = n.getAttribute("class").split(/\s+/).filter(c => CLASSES.has(c));
      keep.length ? n.setAttribute("class", keep.join(" ")) : n.removeAttribute("class");
    }
    if (n.nodeName === "A") {
      const href = safeUrl(n.getAttribute("href"));
      if (href) { n.setAttribute("href", href); n.setAttribute("target", "_blank"); n.setAttribute("rel", "noopener noreferrer"); }
      else { n.removeAttribute("href"); n.removeAttribute("target"); }
    }
    if (/^H[1-6]$/.test(n.nodeName)) { const s = sectionOf(n.textContent || ""); n.setAttribute("class", "sec" + (s ? " " + s : "")); }
    // a paragraph that is only a bold label ("**First frame**", "**Caption:**") reads as a small heading
    if (n.nodeName === "P" && n.firstElementChild && n.firstElementChild.nodeName === "STRONG" && n.childNodes.length <= 2) {
      const rest = (n.textContent || "").replace(n.firstElementChild.textContent || "", "").trim();
      if (!rest || rest === ":") { const sec = sectionOf(n.textContent || ""); n.setAttribute("class", "label" + (sec ? " " + sec : "")); }
    }
  });
}
// Apply fn to the text outside code: fenced blocks (``` or ~~~) and `inline code` are left as written.
function outsideCode(src, fn) {
  return String(src || "").split(/(^(?:```|~~~)[^\n]*\n[\s\S]*?^(?:```|~~~)[ \t]*$|`[^`\n]+`)/m)
    .map((part, i) => i % 2 ? part : fn(part)).join("");
}
// A bold label alone on its line ("**First frame**") starts its own paragraph, so it can read as a heading.
const labels = t => t.replace(/^([ \t]*\*\*[^*\n]{1,80}\*\*:?)[ \t]*\n(?=[ \t]*\S)/gm, "$1\n\n");
// [stage cues] in scripts become muted spans; a [text](url) link is left for marked. Drafts only.
const cueSpans = t => t.replace(/(^|[^!\\\]])\[([^\]\n]{1,120})\](?!\()/g, (m, pre, x) => `${pre}<span class="cue">[${esc(x)}]</span>`);
const prep = (src, draft) => outsideCode(src, t => draft ? cueSpans(labels(t)) : labels(t));
const cues = src => prep(src, true);
// Returns sanitised HTML, or null when the libraries are not loaded (the caller falls back).
// opts.draft: a post or reel script ([cues] are styled); research backs leave brackets as text.
function renderMd(src, libs, opts = {}) {
  const L = libs || (typeof window !== "undefined" ? window : {});
  const M = L.marked, P = L.DOMPurify;
  if (!M || !P || !P.isSupported || typeof M.parse !== "function") return null;
  hook(P);
  const html = M.parse(prep(src, !!opts.draft), { gfm: true, breaks: true, async: false });
  return P.sanitize(html, { ALLOWED_TAGS: TAGS, ALLOWED_ATTR: ["href", "title", "class"], ALLOW_DATA_ATTR: false });
}

// ---------------------------------------------------------------- read state (research and drafts)
// A card's research (or a draft) is "none" (plain icon), "unread" (a new mark) or "read".
// The version is the newest history entry's time. Read time comes from the server when it has one
// (c.research_read_at, draft.read_at), else from this profile's local record {read, ready}.
// "ready" is set when a job they started (or watched) finishes; a version newer than "read" is unread again.
const lastAt = h => (Array.isArray(h) && h.length ? h[h.length - 1].at : null) || null;
const researchVersion = c => c && c.back_md ? (lastAt(c.research_history) || c.research_at || "0") : null;
const draftVersion = d => d && d.text ? (lastAt(d.history) || d.created_at || "0") : null;
const t = x => { const n = Date.parse(x); return isNaN(n) ? (x ? 0 : -1) : n; };
// lastLoaded: when this device last loaded the feed. A version newer than that (and newer than what
// they read) arrived while they were away, so it counts as ready too. The first load ever marks nothing.
function readState(version, serverRead, rec, lastLoaded) {
  if (!version) return "none";
  const read = [serverRead, rec && rec.read].filter(Boolean).sort((a, b) => t(b) - t(a))[0];
  if (read && t(read) >= t(version)) return "read";
  if (read || (rec && rec.ready)) return "unread";
  if (lastLoaded && t(version) > t(lastLoaded)) return "unread";
  return "none";
}
const readKey = (profile, id, platform) => `${profile || "-"}:${id}${platform ? ":" + platform : ""}`;
const DAY_MS = 864e5;
// The local record, wrapped so a blocked or full localStorage never breaks the page. Entries carry the
// time they were last touched ("at"); older than 30 days goes, and only the newest 500 are kept.
function readBook(storage, slot = "feed.read", { now = () => Date.now(), maxAge = 30 * DAY_MS, cap = 500 } = {}) {
  let map = {};
  try { map = JSON.parse(storage.getItem(slot) || "{}") || {}; } catch { map = {}; }
  if (typeof map !== "object" || Array.isArray(map)) map = {};
  const prune = () => {
    const cut = now() - maxAge;
    let keys = Object.keys(map).filter(k => {
      const e = map[k], at = e && Number(e.at);
      if (!at || at < cut) { delete map[k]; return false; }
      return true;
    });
    if (keys.length > cap) {
      keys.sort((a, b) => map[a].at - map[b].at);
      for (const k of keys.slice(0, keys.length - cap)) delete map[k];
    }
  };
  const save = () => { prune(); try { storage.setItem(slot, JSON.stringify(map)); } catch {} };
  const before = JSON.stringify(map); prune();
  if (JSON.stringify(map) !== before) save();
  return {
    get: k => map[k] || {},
    size: () => Object.keys(map).length,
    ready(k, version) {
      const e = map[k] || {}, v = version || new Date(now()).toISOString();
      if (e.ready === v) return;
      map[k] = { ...e, ready: v, at: now() }; save();
    },
    // they have read this version; nothing is written if that is already recorded
    read(k, version) {
      const e = map[k] || {};
      if (e.read === version && !e.ready) return false;
      map[k] = { read: version, at: now() }; save(); return true;
    },
  };
}

// ---- what the refresh button offers, from how the last run went (/api/run/last)
const nParts = n => `${n} failed part${n === 1 ? "" : "s"}`;
function runChoices(last) {
  const l = last || {}, go = !!l.can_continue, fix = !!l.can_repair;
  const wait = (l.waiting || []).length ? ` ${l.waiting.join(". ")}: see the Status tab.` : "";
  const parts = (l.parts || []).map(p => `${p.name} (${p.n})`).join(", ");
  if (!go && !fix) return { title: "Start research?", buttons: [{ act: "run-done", label: "Start research" }],
    text: "Runs the entire research for today on the Mac. It goes deep, so it takes a few hours, and new cards appear on top when it's done. Keep the Mac awake." + wait };
  const why = l.why ? ` (${String(l.why).replace(/[.\s]+$/, "").slice(0, 160)})` : "";
  const text = (go ? `The last run stopped before it finished${why}. It got to: ${l.step || "the start"}. Continue picks up there and keeps everything it found.` : "The last run finished, but some parts failed.")
    + (fix ? ` ${go ? "Failed along the way" : "Repair tries only these again"}: ${parts || nParts(l.failed)}.` : "") + wait
    + " Starting fresh reads every platform again; nothing collected is deleted.";
  return { title: go ? "Continue the last run?" : "Repair the last run?", text, buttons: [
    ...(go ? [{ act: "run-continue", label: "Continue the run" }] : []),
    ...(fix ? [{ act: "run-repair", label: `Repair ${nParts(l.failed)}` }] : []),
    { act: "run-done", label: "Start fresh" }] };
}

// ---- "Right now" in the run's progress sheet: the last few things the run did, and whether it has gone quiet
function activityHtml(a) {
  if (!a) return "";
  const q = a.quiet, m = Math.round(q / 60);
  const line = q == null ? "Starting up…"
    : q < 120 ? `Last activity ${q} s ago.`
    : q < 900 ? `Nothing new for ${m} min. It's still running: long steps go quiet while Claude reads and thinks.`
    : `Nothing new for ${m} min. It may be stuck. If you stop it, what it found so far is kept.`;
  return `<h3 class="sec">Right now</h3><p class="progline live${q >= 900 ? " warn" : ""}">${esc(line)}</p>`
    + (a.lines.length ? `<ul class="prognotes now">${a.lines.map(l => `<li><time>${esc(new Date(l.at).toTimeString().slice(0, 8))}</time><span>${esc(l.text)}${l.times > 1 ? ` ×${Number(l.times)}` : ""}</span></li>`).join("")}</ul>` : "");
}

// ---- the Status tab
const ACC_STATE = { signed_in: "Signed in", signed_out: "Signed out", none: "Not signed in", unknown: "Not checked" };
// Newsletters come through lark-cli's own login, which is made in Terminal and ends on a set day.
function larkHtml(a) {
  const time = t => (t && when(t)) || "Never", n = a.found;
  const note = a.state === "none" ? "Optional: newsletters are read from a Lark mailbox with lark-cli. RSS covers most of them without it."
    : a.state === "signed_out" ? "The login has ended, so runs skip newsletters. On the Mac, run lark-cli auth login in Terminal."
    : a.error ? `The last try failed: ${a.error}`
    : n != null ? `The last read found ${n} newsletter${n === 1 ? "" : "s"}.` : "Newsletters are read at the start of each full run.";
  return `<article class="acct">
      <div class="acct-top"><span class="lg">${markOf("newsletter")}</span><h2>Newsletters (Lark)</h2>
        <span class="acct-state ${a.state === "signed_in" ? "ok" : a.state === "signed_out" ? "bad" : ""}">${esc(own(ACC_STATE, a.state) ? ACC_STATE[a.state] : "")}</span></div>
      <dl><div><dt>Last login</dt><dd>${esc(time(a.last_login))}</dd></div><div><dt>${a.state === "signed_out" ? "Login ended" : "Login ends"}</dt><dd>${esc((a.expires && when(a.expires)) || "–")}</dd></div><div><dt>Last read</dt><dd>${esc(time(a.last_fetched))}</dd></div></dl>
      <p class="acct-note">${esc(note)}</p>
    </article>`;
}
function accountsHtml({ accounts = [], login = null, local = false, lark = null }) {
  const busy = !!login && login.status === "running";
  const time = t => (t && when(t)) || "Never";
  const row = a => {
    const mine = login && login.platform === a.platform ? login : null, fresh = busy && mine && a.state === "signed_in" && Date.parse(a.last_checked) / 1000 > login.started;
    const open = busy && mine && !fresh;
    const label = a.state === "signed_in" ? "Check sign-in" : a.state === "signed_out" ? "Sign in again" : "Sign in";
    const note = fresh ? "You're in. Chrome is closing, which can take up to half a minute."
      : open ? "Finish signing in, in the Chrome window on this Mac. It closes by itself."
      : mine && mine.status === "error" && a.state !== "signed_in" ? mine.error || "The sign-in didn't finish."
      : a.off ? "Switched off, so research doesn't read it. docs/research-accounts.md says how to turn it on." : "";
    return `<article class="acct">
      <div class="acct-top"><span class="lg">${markOf(a.platform)}</span><h2>${esc(a.name)}</h2>
        <span class="acct-state ${a.state === "signed_in" ? "ok" : a.state === "signed_out" ? "bad" : ""}">${esc(open ? "Signing in…" : own(ACC_STATE, a.state) ? ACC_STATE[a.state] : "")}</span></div>
      <dl><div><dt>Last login</dt><dd>${esc(time(a.last_login))}</dd></div><div><dt>Last fetched</dt><dd>${esc(time(a.last_fetched))}</dd></div><div><dt>Last used</dt><dd>${esc(time(a.last_used))}</dd></div></dl>
      ${note ? `<p class="acct-note">${esc(note)}</p>` : ""}
      ${local ? `<button class="acct-go needs-net" data-act="login" data-p="${esc(a.platform)}"${busy ? " disabled" : ""}>${label}</button>` : ""}
    </article>`;
  };
  return `<p class="acct-intro">Research reads these sites through accounts you sign in to. Use spare accounts, not your main ones. RSS, GitHub and the web need no account.${local ? "" : " To sign in, open the feed on the Mac, or run <code>./feed login</code> there."}</p>`
    + accounts.map(row).join("") + (lark ? larkHtml(lark) : "");
}
// A dot on the tab: an account in use (or Lark) was signed out, or none has been set up yet.
const accountsNeedYou = ({ accounts = [], lark = null }) => (!!lark && lark.state === "signed_out") || accounts.some(a => !a.off && a.state === "signed_out") || !accounts.some(a => a.state === "signed_in");

// About you: the reader's half of the research prompt.
const ABOUT = [
  ["who", "Who you are", "Your work, what you know, and why you read this feed."],
  ["more", "More of", "What you'd be annoyed to miss: subjects, kinds of story, people, companies."],
  ["less", "Less of", "What you'd scroll past. Most of it ends up at the bottom, or hidden."],
  ["subjects", "Subjects to search for", "Up to 12, with commas between them. Each run searches for these."]];
function aboutHtml(a) {
  return `<form class="about" id="aboutForm">
    <p class="acct-intro">Research reads this to choose and rank your stories. Everyone who uses this feed shares it. ${a.default ? "This is the starting point, written for people who work with AI: make it yours." : ""}</p>
    ${ABOUT.map(([k, label, help]) => `<label class="about-f"><span>${label}</span><small id="ab-${k}">${help}</small><textarea name="${k}" maxlength="2000" rows="${k === "subjects" ? 2 : 4}" aria-describedby="ab-${k}">${esc(a[k] || "")}</textarea></label>`).join("")}
    <label class="about-c"><input type="checkbox" name="ai_sources"${a.ai_sources ? " checked" : ""}><span>Also read the built-in AI sources<small>Techmeme, OpenAI, Hugging Face, AI subreddits, GitHub trending and others. Turn this off if your feed isn't about AI.</small></span></label>
    <div class="about-go"><button type="submit" class="acct-go needs-net">Save</button>${a.default ? "" : `<button type="button" class="about-reset needs-net" data-act="about-reset">Back to the starting text</button>`}</div>
    <p class="acct-note">It counts from the next Refresh. Stories you already have keep their order.</p>
  </form>`;
}

const api = { aboutHtml, runChoices, activityHtml, accountsHtml, accountsNeedYou, readState, readKey, readBook, researchVersion, draftVersion, renderMd, cues, sectionOf, esc, PLAT, BRANDS, MARK_ICON, icon, safeUrl, name, brand, markOf, when, why, versionsHtml };
if (typeof module !== "undefined" && module.exports) module.exports = api; else root.FeedUtil = api;
})(this);
