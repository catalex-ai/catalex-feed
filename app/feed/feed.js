/* ScrollSitter: the research feed page. No build step. Talks to the feed server's /api. */
(() => {
"use strict";

// ---------------------------------------------------------------- small helpers
const { esc, PLAT, icon, safeUrl, name, brand, markOf, when, why, versionsHtml, renderMd, runChoices, activityHtml, accountsHtml, accountsNeedYou,
  aboutHtml, readState, readKey, readBook, researchVersion, draftVersion } = window.FeedUtil;
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch {} },
};
const SAVE_PLATS = ["x", "linkedin", "instagram"];
const FIT_PLATS = ["x", "linkedin", "instagram"];
const KIND_NAMES = { breaking: "Breaking", launch: "Launch", funding: "Funding", regulation: "Regulation", report: "Report",
  conference: "Conference", opinion: "Opinion", explainer: "Explainer", evergreen: "Evergreen" };
const DIG_PLATS = ["x", "linkedin", "instagram", "reddit", "substack", "web"];
const CHIPS = { saved: ["x", "linkedin", "instagram", "reddit"], follow: ["x", "linkedin", "instagram", "reddit", "substack"] };
const AVATAR_COLORS = ["#3E8E86", "#7C6FC4", "#C27C5A", "#4F7FB8", "#B0677F", "#6E8F4E"];
const utcDay = (d = new Date()) => d.toISOString().slice(0, 10);
const hhmm = t => { const d = new Date(typeof t === "number" && t < 1e12 ? t * 1000 : t); return isNaN(d) ? "" : d.toTimeString().slice(0, 5); };
const fmtCount = n => n >= 1e6 ? (n / 1e6).toFixed(1).replace(/\.0$/, "") + "M" : n >= 1e3 ? (n / 1e3).toFixed(1).replace(/\.0$/, "") + "K" : String(n);
const listNames = a => a.length < 2 ? a.join("") : a.slice(0, -1).join(", ") + " and " + a[a.length - 1];
const colorFor = slug => AVATAR_COLORS[[...String(slug)].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7) % AVATAR_COLORS.length];

let toastTimer;
let toastAct = null, toastBusy = false;
const toastQ = [];
// toast(msg) says something; toast(msg, detail, onTap, opts) is a quiet notice they can tap (or Enter/Space).
// Toasts queue: the next one shows when the current one has had its time (4 s, or 2.6 s for a plain one).
// opts.key: one queued toast per key (a newer one replaces it). opts.stale(): checked when its turn comes;
// true (they already read it, or it is on screen) drops it.
function toast(msg, detail, onTap, opts = {}) {
  const item = { msg, detail, onTap, key: opts.key, stale: opts.stale };
  const at = item.key ? toastQ.findIndex(x => x.key === item.key) : -1;
  if (at >= 0) toastQ[at] = item; else toastQ.push(item);
  if (!toastBusy) nextToast();
}
function nextToast() {
  const t = $("#toast");
  let item = toastQ.shift();
  while (item && item.stale && (() => { try { return item.stale(); } catch { return false; } })()) item = toastQ.shift();
  clearTimeout(toastTimer);
  if (!item) { toastBusy = false; t.classList.remove("on", "act"); toastAct = null; t.removeAttribute("role"); t.removeAttribute("tabindex"); t.setAttribute("role", "status"); return; }
  toastBusy = true;
  const { msg, detail, onTap } = item;
  t.innerHTML = detail ? `<b>${esc(msg)}</b><span>${esc(detail)}</span>` : esc(msg);
  toastAct = onTap || null;
  t.classList.toggle("act", !!onTap);
  if (onTap) { t.setAttribute("role", "button"); t.setAttribute("tabindex", "0"); t.setAttribute("aria-label", `${msg}: ${detail || ""}. Open it`); }
  else { t.setAttribute("role", "status"); t.removeAttribute("tabindex"); t.removeAttribute("aria-label"); }
  t.classList.add("on");
  toastTimer = setTimeout(nextToast, onTap ? 4000 : 2600);
}

// ---------------------------------------------------------------- token and profile
const params = new URLSearchParams(location.search);
if (params.get("t")) {
  store.set("feed.token", params.get("t"));
  params.delete("t");
  try { history.replaceState(null, "", location.pathname + (params.toString() ? "?" + params : "") + location.hash); } catch {}
}
const TOKEN = store.get("feed.token") || "";
let profile = null;
try { profile = JSON.parse(store.get("feed.profile") || "null"); } catch {}

const S = {
  tab: "feed",
  feedMore: true,      // the server may have more feed cards past the ones loaded
  feedLoading: false,
  cards: { feed: [], saved: [], follow: [] },
  filters: { saved: new Set(), follow: new Set() },
  jobs: {},            // job id -> {id, kind, started, platform, target}
  digs: {},            // topic id -> platform while a dig on it runs
  writing: {},         // "<id>:<platform>" -> true while create/revise runs
  savedSel: {},        // saved card id -> platform shown
  asking: {},          // feed card id -> true while an ask runs
  styles: {},          // saved card id -> what they typed in "How should it sound?"
  seenSent: new Set(),
  sheetFor: null,
  arch: { feed: false, follow: false },   // the tab is showing its archive
  fit: FIT_PLATS.includes(store.get("feed-fit")) ? store.get("feed-fit") : "",   // "Relevant for" filter ("" = all)
};

// ---------------------------------------------------------------- generating and read marks
let LS; try { LS = window.localStorage; } catch { LS = null; }
const BOOK = readBook(LS || { getItem: () => null, setItem() {} });
const me = () => (profile && profile.slug) || "-";
const findCard = (tab, id) => S.cards[tab].find(x => x.id === id);
const rState = c => readState(researchVersion(c), c.research_read_at, BOOK.get(readKey(me(), c.id)));
const dState = (c, p) => { const d = (c.drafts || {})[p]; return readState(draftVersion(d), d && d.read_at, BOOK.get(readKey(me(), c.id, p))); };
const RESEARCH_JOBS = ["flip", "ask"], DRAFT_JOBS = ["create", "revise"];
const genFor = (kinds, id, p) => Object.values(S.jobs).some(j => kinds.includes(j.kind) && (!id || j.target === id) && (!p || j.platform === p));
// Read = they have seen this version: the stored value is the version itself, compared by readState.
function markReadResearch(id) {
  const c = findCard("feed", id); if (!c || !c.back_md || rState(c) === "read") return;
  if (BOOK.read(readKey(me(), id), researchVersion(c))) paintMarks();
}
function markReadDraft(id, p) {
  const c = findCard("saved", id), d = c && (c.drafts || {})[p]; if (!d || dState(c, p) === "read") return;
  if (BOOK.read(readKey(me(), id, p), draftVersion(d))) paintMarks();
}
// Something counts as read once at least half of it (or half the screen, for a long back) has been on
// screen for a full second: the research back of a flipped card, or a draft.
const halfOn = (rect, box) => rect.height >= Math.min(box.height, innerHeight) * .5 && rect.height > 0;
function readNow(target) {
  const card = target.closest(".card"); if (!card || !target.isConnected || document.hidden) return;
  const r = target.getBoundingClientRect(), vis = { height: Math.max(0, Math.min(r.bottom, innerHeight) - Math.max(r.top, 0)) };
  if (!halfOn(vis, r)) return;
  if (target.classList.contains("back")) { if (S.tab === "feed" && card.classList.contains("flipped")) markReadResearch(card.dataset.id); }
  else if (S.tab === "saved") markReadDraft(card.dataset.id, target.dataset.p);
}
const seenIO = "IntersectionObserver" in window ? new IntersectionObserver(es => {
  for (const e of es) {
    const ok = e.isIntersecting && halfOn(e.intersectionRect, e.boundingClientRect)
      && (!e.target.classList.contains("back") || e.target.closest(".card.flipped"));
    if (!ok) { clearTimeout(e.target._seenT); e.target._seenT = null; continue; }
    if (!e.target._seenT) e.target._seenT = setTimeout(() => { e.target._seenT = null; readNow(e.target); }, 1000);
  }
}, { threshold: [0, .25, .5, .75, 1] }) : null;
function watchSeen(target) {
  if (!target) return;
  if (!seenIO) { setTimeout(() => readNow(target), 1000); return; }
  clearTimeout(target._seenT); target._seenT = null;
  seenIO.unobserve(target); seenIO.observe(target);      // a fresh observation reports where it is now
}
// The back of this card was just turned to (or its text changed): start the one-second look again.
const scheduleRead = id => { const el = cardEl("feed", id); if (el && el.classList.contains("flipped")) watchSeen($(".back", el)); };
// Paint the small marks without redrawing cards: generating (pulse), unread (dot), read (tinted book).
function paintMarks() {
  for (const el of $$("#feedList .card")) {
    const c = findCard("feed", el.dataset.id); if (!c) continue;
    const gen = genFor(RESEARCH_JOBS, c.id), st = gen ? "none" : rState(c);
    el.classList.toggle("gen", gen); el.classList.toggle("r-unread", st === "unread"); el.classList.toggle("r-read", st === "read");
    const b = $(".front .flip", el);
    if (b) {
      b.setAttribute("aria-label", gen ? "Read the research (being written)" : st === "unread" ? "Read the research (new)" : st === "read" ? "Read the research again" : "Read the research");
      const u = $("use", b); if (u) u.setAttribute("href", st === "read" ? "#i-flip-read" : "#i-flip");
    }
  }
  for (const el of $$("#savedList .card")) {
    const c = findCard("saved", el.dataset.id); if (!c) continue;
    el.classList.toggle("gen", genFor(DRAFT_JOBS, c.id));
    let unread = false;
    for (const b of $$(".mk", el)) {
      const st = S.writing[`${c.id}:${b.dataset.p}`] ? "none" : dState(c, b.dataset.p);
      b.classList.toggle("unread", st === "unread"); b.classList.toggle("read", st === "read");
      unread = unread || st === "unread";
    }
    el.classList.toggle("r-unread", unread);
    for (const d of $$(".draft[data-p]", el)) if (!d._obs) { d._obs = 1; watchSeen(d); }
  }
  for (const b of $$("#feedList .card.flipped .back")) if (!b._obs) { b._obs = 1; watchSeen(b); }
  $$('[data-tab="feed"]').forEach(b => b.classList.toggle("gen", genFor(RESEARCH_JOBS)));
  $$('[data-tab="saved"]').forEach(b => b.classList.toggle("gen", genFor(DRAFT_JOBS)));
}
// Research that arrived while they were away (newer than their last load on this device, and newer than
// what they read) shows as ready. The first load on a device marks nothing.
function catchUp(cards) {
  const slot = `feed.loaded.${me()}`, prev = store.get(slot);
  for (const c of cards) {
    const k = readKey(me(), c.id), rec = BOOK.get(k);
    if (!rec.ready && readState(researchVersion(c), c.research_read_at, rec, prev) === "unread" && !rec.read) BOOK.ready(k);
  }
  store.set(slot, new Date().toISOString());
}
function openResearch(id) {
  if (S.tab !== "feed") setTab("feed");
  const el = cardEl("feed", id), c = findCard("feed", id); if (!el || !c) return;
  el.scrollIntoView({ block: "start", behavior: reduced() ? "auto" : "smooth" });
  if (!el.classList.contains("flipped")) setTimeout(() => flip({ el: cardEl("feed", id), c, tab: "feed" }), reduced() ? 0 : 350);
  else scheduleRead(id);
}
function openDraft(id, p) {
  if (S.tab !== "saved") setTab("saved");
  S.savedSel[id] = p; rerenderCard("saved", id);
  const el = cardEl("saved", id); if (el) ($(".draft", el) || el).scrollIntoView({ block: "center", behavior: reduced() ? "auto" : "smooth" });
}
const onScreen = el => { if (!el || document.hidden) return false; const r = el.getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight; };

const shotSrc = u => u ? u + (u.includes("?") ? "&" : "?") + "t=" + encodeURIComponent(TOKEN) : "";
const headers = (json, as) => {
  const h = { "X-Feed-Token": TOKEN };
  const slug = as || (profile && profile.slug);
  if (slug) h["X-Feed-Profile"] = slug;
  if (json) h["Content-Type"] = "application/json";
  return h;
};
async function api(path, body, as) {
  const r = await fetch(path, body === undefined ? { headers: headers(false, as) }
    : { method: "POST", headers: headers(true, as), body: JSON.stringify(body) });
  let data = null;
  try { data = await r.json(); } catch {}
  if (!r.ok) { const e = new Error((data && data.error) || `${r.status}`); e.status = r.status; throw e; }
  return data;
}

// ---------------------------------------------------------------- offline queue for marks
const Q = {
  db: null,
  open() {
    if (this.db) return Promise.resolve(this.db);
    return new Promise((res, rej) => {
      try {
        const rq = indexedDB.open("feed-queue", 1);
        rq.onupgradeneeded = () => rq.result.createObjectStore("marks", { autoIncrement: true });
        rq.onsuccess = () => { this.db = rq.result; res(this.db); };
        rq.onerror = () => rej(rq.error);
      } catch (e) { rej(e); }
    });
  },
  async tx(mode, fn) {
    const db = await this.open();
    return new Promise((res, rej) => {
      const t = db.transaction("marks", mode); const out = fn(t.objectStore("marks"));
      t.oncomplete = () => res(out && "result" in out ? out.result : undefined); t.onerror = () => rej(t.error);
    });
  },
  async add(item) { try { await this.tx("readwrite", s => s.add(item)); return true; } catch { return false; } },
  async replay() {
    if (!navigator.onLine) return;
    try {
      const db = await this.open();
      const rows = await new Promise((res, rej) => {
        const out = []; const t = db.transaction("marks", "readonly");
        t.objectStore("marks").openCursor().onsuccess = e => { const c = e.target.result; if (c) { out.push([c.key, c.value]); c.continue(); } };
        t.oncomplete = () => res(out); t.onerror = () => rej(t.error);
      });
      for (const [key, item] of rows) {
        try { await api("/api/mark", item.body, item.profile); } // as the profile that made the mark
        catch (e) { if (!e.status || e.status === 401 || e.status === 403) return; } // offline or no key yet: keep; a real refusal: drop
        await this.tx("readwrite", s => s.delete(key));
      }
      if (rows.length) toast("Synced what you did offline");
    } catch {}
  },
};

async function mark(body) {
  const item = { body, profile: profile && profile.slug, at: Date.now() };
  if (navigator.onLine) {
    try { await api("/api/mark", body); return true; }
    catch (e) {
      if (e.status === 400 && /Unknown collection or action/.test(e.message)) { toast("The laptop is running an older feed", "Restart ./feed serve on the Mac, then try again"); return false; }
      if (e.status) { toast(`Couldn't save that: ${e.message}`); return false; }
    }
  }
  if (await Q.add(item)) { toast("Saved on this phone; it syncs when you're back online"); return true; }
  toast("Couldn't save that offline"); return false;
}

// ---------------------------------------------------------------- jobs
function needsNet() {
  if (navigator.onLine) return false;
  toast("Needs connection: this runs on the laptop");
  return true;
}
const FINAL = s => s && !["running", "queued", "starting", "pending"].includes(s);
async function startJob(body, info) {
  if (needsNet()) return null;
  try {
    const r = await api("/api/job", body);
    const id = r && (r.job || r.id);
    if (!id) throw new Error("no job id");
    const j = { id, kind: body.kind, started: (r && r.started) || Date.now() / 1000, ...(r && r.day ? { day: r.day } : body.day ? { day: body.day } : {}), ...info };
    S.jobs[id] = j; showRunning(); return j;
  } catch (e) { toast(`Couldn't start: ${e.message}`); return null; }
}
function watch(job, done) {
  const tick = async () => {
    let r;
    try { r = await api("/api/job?id=" + encodeURIComponent(job.id)); }
    catch (e) { if (e.status === 404) r = { status: "gone" }; else return setTimeout(tick, document.hidden ? 10000 : 3000); }
    if (r && r.started) job.started = r.started;
    if (!FINAL(r && r.status)) { showRunning(); return setTimeout(tick, document.hidden ? 10000 : 3000); }
    delete S.jobs[job.id]; showRunning();
    done(r);
  };
  setTimeout(tick, 3000);
}
const failed = r => r && ["error", "failed", "gone", "timeout"].includes(r.status);
const stopped = r => !!r && r.status === "stopped";      // stopped by the reader or by the laptop: nothing new was written

// An empty feed says what's going on: how to start, or that a run is under way.
function paintEmpty() {
  const el = $(LIST.feed), going = Object.values(S.jobs).some(x => x.kind === "refresh");
  if ($(".empty", el) && !S.cards.feed.length && (el.dataset.going === "1") !== going) render("feed");
}
function showRunning() {
  paintMarks(); paintEmpty(); markRefresh();
  const kind = S.tab === "follow" ? "followmore" : S.tab === "feed" ? "refresh" : null;
  const j = kind && Object.values(S.jobs).find(x => x.kind === kind);
  const top = $("#top"), run = $("#running");
  top.classList.toggle("is-running", !!j);
  run.hidden = !j; $("#stop").hidden = !j;
  if (j) run.textContent = `${kind === "refresh" ? "researching" : "finding people"} since ${hhmm(j.started)}`;
  const more = $('[data-act="followmore"]');
  const fm = Object.values(S.jobs).find(x => x.kind === "followmore");
  more.disabled = !!fm; $("span", more).textContent = fm ? `Finding people since ${hhmm(fm.started)}` : "Find more";
  $$('[data-picks="dig"] .pick').forEach(b => b.classList.toggle("busy",
    Object.values(S.jobs).some(x => x.kind === "dig" && x.platform === b.dataset.p)));
}

async function restoreJobs() {
  let list;
  try { list = await api("/api/jobs"); } catch { return; }
  list = Array.isArray(list) ? list : (list && list.jobs) || [];
  for (const raw of list) {
    if (FINAL(raw.status)) continue;
    const id = raw.id || raw.job; if (!id || S.jobs[id]) continue;
    const key = String(raw.key || "");
    const kind = raw.kind || key.split(":")[0];
    const j = { id, kind, started: raw.started, day: raw.day, mode: raw.mode, platform: raw.platform || (kind === "dig" ? key.split(":")[1] : undefined),
      target: raw.topic_id || raw.target };
    S.jobs[id] = j;
    if (kind === "refresh" || kind === "followmore") watch(j, r => afterLong(kind, r));
    else if (kind === "dig") { if (j.target) S.digs[j.target] = j.platform; watch(j, r => afterDig(j, r)); }
    else if (kind === "flip" && j.target) { const c = findCard("feed", j.target); if (c) c._flipping = true; watch(j, r => afterFlip(j.target, r)); }
    else if (kind === "ask" && j.target) { S.asking[j.target] = true; watch(j, r => afterAsk(j.target, r)); }
    else if ((kind === "create" || kind === "revise") && j.target && profile && key.split(":")[1] === profile.slug) {
      const wk = `${j.target}:${j.platform}`; S.writing[wk] = true; watch(j, r => afterDraft(wk, r));
    }
  }
  showRunning();
}

// ---------------------------------------------------------------- markdown (back of the card)
// Markdown links are split out first, so a bare URL inside link text never becomes a nested <a>.
const A = (href, text) => `<a href="${href}" target="_blank" rel="noopener noreferrer">${text}</a>`;
const fmt = e => e
  .replace(/`([^`]+)`/g, "<code>$1</code>")
  .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
  .replace(/(^|[\s(])[*_]([^*_\s][^*_]*)[*_](?=[\s).,;:!?]|$)/g, "$1<em>$2</em>");
const plain = t => fmt(esc(t).replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, (m, pre, u) => pre + A(u, u)));
function inline(s) {
  const re = /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g;
  let out = "", last = 0, m;
  while ((m = re.exec(s))) { out += plain(s.slice(last, m.index)) + A(esc(m[2]), fmt(esc(m[1]))); last = re.lastIndex; }
  return out + plain(s.slice(last));
}
function md(src) {
  let out = "", list = null, para = [];
  const flushP = () => { if (para.length) { out += `<p>${inline(para.join(" "))}</p>`; para = []; } };
  const flushL = () => { if (list) { out += `</${list}>`; list = null; } };
  const item = (tag, text) => { flushP(); if (list !== tag) { flushL(); out += `<${tag}>`; list = tag; } out += `<li>${inline(text)}</li>`; };
  for (const raw of String(src || "").replace(/\r/g, "").split("\n")) {
    const l = raw.trim(); let m;
    if (!l) { flushP(); flushL(); continue; }
    if ((m = l.match(/^#{1,6}\s+(.*)$/))) { flushP(); flushL(); out += `<h3>${inline(m[1])}</h3>`; continue; }
    if ((m = l.match(/^[-*+•]\s+(.*)$/))) { item("ul", m[1]); continue; }
    if ((m = l.match(/^\d+[.)]\s+(.*)$/))) { item("ol", m[1]); continue; }
    if (list && /^\s{2,}/.test(raw)) { out = out.replace(/<\/li>$/, " " + inline(l) + "</li>"); continue; }
    flushL(); para.push(l);
  }
  flushP(); flushL();
  return out;
}

// marked + DOMPurify (vendored next to this file); the small renderer above is only the fallback.
const rich = src => { try { const h = renderMd(src); if (h != null) return h; } catch {} return md(src); };
const richDraft = src => { try { const h = renderMd(src, null, { draft: true }); if (h != null) return h; } catch {} return `<div style="white-space:pre-wrap">${esc(src)}</div>`; };

// ---------------------------------------------------------------- card pieces
function metaLine(c, { follow = false } = {}) {
  const bits = [];
  if (follow) {
    if (c.platforms && c.platforms[0]) bits.push(`<span>${esc(name(c.platforms[0]))}</span>`);
    if (c.stats) bits.push(`<span>${esc(c.stats)}</span>`);
    return `<div class="meta">${bits.join("")}</div>`;
  }
  const hasRaw = "views" in c || "age" in c;
  if (hasRaw) {
    if (c.views != null) bits.push(`<span>${icon("i-eye", "Views")}${esc(c.views_label || fmtCount(c.views))}</span>`);
    if (c.age) bits.push(`<span>${icon("i-clock", "Age")}${esc(c.age)}</span>`);
  } else if (c.stats) bits.push(`<span>${esc(c.stats)}</span>`);
  if (c.rising) bits.push(`<span class="up">${icon("i-up", "Rising")}</span>`);
  const links = c.platform_links || {};
  const plats = (c.platforms || []).map(p => safeUrl(links[p])
    ? `<a class="pl" href="${esc(safeUrl(links[p]))}" target="_blank" rel="noopener noreferrer" data-act="open" title="Top post on ${esc(name(p))}" aria-label="Open the top post on ${esc(name(p))}">${markOf(p)}</a>`
    : `<b title="${esc(name(p))}" aria-label="${esc(name(p))}">${markOf(p)}</b>`).join("");
  return `<div class="meta">${bits.join("")}<span class="plats">${plats}</span></div>`;
}
// Where it fits, its score (tap for the parts) and its flags.
// The front's one info row: views and age (and Reply now). Where the posts came from is on the back.
function feedMeta(c) {
  const bits = [];
  if (c.views != null) bits.push(`<span>${icon("i-eye", "Views")}${esc(c.views_label || fmtCount(c.views))}</span>`);
  if (c.age) bits.push(`<span>${icon("i-clock", "Age")}${esc(c.age)}</span>`);
  if (c.reply_now) bits.push(`<a class="tag hot" href="${esc(safeUrl(c.reply_now) || "#")}" target="_blank" rel="noopener noreferrer" data-act="open">Reply now</a>`);
  return bits.length ? `<div class="meta">${bits.join("")}</div>` : "";
}
// Relevant for: small platform marks in the button row.
function fitBadges(c) {
  const fit = c.fit || null;
  const plats = fit ? FIT_PLATS.filter(p => fit[p]) : [];
  if (!plats.length) return "";
  return `<span class="fits" aria-label="Relevant for ${esc(listNames(plats.map(name)))}">${plats.map(p =>
    `<b class="fitb" title="Relevant for ${esc(name(p))}" aria-hidden="true">${markOf(p)}</b>`).join("")}</span>`;
}
// The back's sources row: each platform the story was found on, linked to its top post there.
function sourcesHtml(c) {
  const links = c.platform_links || {};
  const plats = (c.platforms || []).map(p => safeUrl(links[p])
    ? `<a class="pl" href="${esc(safeUrl(links[p]))}" target="_blank" rel="noopener noreferrer" data-act="open" title="Top post on ${esc(name(p))}">${markOf(p)}<span>${esc(name(p))}</span></a>`
    : `<b class="pl" title="${esc(name(p))}">${markOf(p)}<span>${esc(name(p))}</span></b>`).join("");
  return plats ? `<h3 class="sec">Found on</h3><div class="srcs">${plats}</div>` : "";
}
// The back's first part: why it fits each platform, the angle, what people ask, earlier events.
function whyHtml(c) {
  let h = sourcesHtml(c);
  const fit = c.fit || {};
  const rows = FIT_PLATS.filter(p => fit[p]);
  if (rows.length) h += `<h3 class="sec">Why it fits</h3><ul class="why">${rows.map(p => `<li><span class="lg" aria-hidden="true">${markOf(p)}</span><span><b>${esc(name(p))}:</b> ${esc(fit[p])}</span></li>`).join("")}</ul>`;
  if (c.angle) h += `<h3 class="sec">Your angle</h3><p>${esc(c.angle)}</p>`;
  if (c.new_to_add) h += `<h3 class="sec">What's not been said</h3><p>${esc(c.new_to_add)}</p>`;
  if (c.asks && c.asks.length) h += `<h3 class="sec">What people ask</h3><ul>${c.asks.map(a => `<li>${esc(a)}</li>`).join("")}</ul>`;
  if (c.earlier && c.earlier.length) h += `<h3 class="sec">Earlier on this</h3><ul>${c.earlier.map(e => `<li>${esc(e.headline)} <span class="quiet-inline">${esc(dayName(e.day))}</span></li>`).join("")}</ul>`;
  return h ? `<div class="whyfit">${h}</div>` : "";
}
const LIST_NAMES = { "x-news": "X's Today's News", "linkedin-news": "LinkedIn News" };
const listName = l => LIST_NAMES[l] || (/^reddit-/.test(l) ? `Reddit top of the day (r/${l.slice(7)})` : l);
function openScore(k) {
  const c = k.c, p = c.parts; if (!p) return;
  const ok = v => typeof v === "number" && isFinite(v);
  const num = v => ok(v) ? String(Number(v.toPrecision(3))) : "not known";
  const est = new Set(p.estimated || []);
  const hrs = h => !ok(h) ? "an unknown time" : h < 48 ? `${Math.round(h)} hours` : `${Math.round(h / 24)} days`;
  const plat = p.platform ? name(p.platform) : "";
  $("#scoreTitle").textContent = `Relevance ${c.score}`;
  $("#scoreFor").textContent = S.fit && c.fits === false
    ? `Not made for ${name(S.fit)}, so it sits under "More stories" there. Its relevance on ${plat}, where it does best, is ${c.score.toFixed(2)}.`
    : plat ? `Its relevance for ${plat}${S.fit ? "" : ", the platform it does best on"}.` : "";
  const age = p.phase === "evergreen" ? `It was last shared widely ${hrs(p.age_hours)} before the last research run.`
    : p.phase === "news_again" ? `It's an older story, but people started talking about it again ${hrs(p.age_hours)} before the last research run.`
    : `The news happened ${hrs(p.age_hours)} before the last research run.`;
  const row = (label, value, kind, why) =>
    `<div><dt>${esc(label)}<small>${esc(kind)}</small></dt><dd>${esc(value)}</dd><p>${esc(why)}</p></div>`;
  $("#scoreParts").innerHTML =
      row("Virality", num(p.virality), "a scale",
        (est.has("virality") ? "Its posts show no counts, so this is the day's typical value. " : "") + "How much reach its 3 strongest posts got (views, likes, reposts, replies, quotes, saves, and the likes on the best reply), compared with a good post on the same platform. Higher when a post got far more views than its account usually does.")
    + row("Interest to you", ok(p.interest) ? `${p.interest} of 10` : num(p.audience), "a scale",
        (est.has("audience") ? "Not judged yet, so this is the day's typical value. " : "") + "How much you'd want this story, judged from About you. Something only loosely related scores low however viral it is." + (ok(p.interest) ? ` It counts as ${num(p.audience)} below.` : ""))
    + row("Freshness", num(p.freshness), "a scale",
        `${age} News like this stays fresh for about ${hrs(p.window_hours)} on ${plat || "this platform"}, then fades fast.`)
    + row("Angle", p.angle ? "Yes" : "No", "yes or no",
        p.angle ? "There's something you could add to it in a post." : "No angle was found, so it's pushed down hard.")
    + row("Sources", ok(p.references) ? String(p.references) : "not known", "a count",
        "Separate people and websites carrying the story. One source counts for less; three or more count in full.")
    + row("Momentum", num(p.momentum), "a scale",
        p.momentum > 1.01 ? "Its posts were still growing when checked again at the end of the run."
        : p.momentum < 0.99 ? "Its posts had stopped growing when checked again at the end of the run."
        : "Not checked again yet, so it counts as steady.")
    + row("Trending lists", (p.trend_lists || []).length ? p.trend_lists.map(listName).join(", ") : "None", "a scale",
        (p.trend_lists || []).length
          ? "The platforms put it on their own trending lists. It counts more the higher it sat and the more checks found it there."
          : "It wasn't on any platform's own trending list when we looked.");
  // the formula, written out with this story's own numbers
  // a missing part counts as 1 (no effect) and says so, so the sum always works
  const w = ok(p.fresh_weight) ? p.fresh_weight : 1;
  const pow = w === 1 ? "" : w === 2 ? "²" : w === 3 ? "³" : ` to the power ${w}`;
  const steps = [
    ["Virality × interest, square-rooted", `√(${num(p.virality)} × ${num(p.audience)})`,
      ok(p.virality) && ok(p.audience) ? Math.sqrt(p.virality * p.audience) : NaN],
    [w === 1 ? "Freshness" : `Freshness, multiplied in ${w} times`, `${num(p.freshness)}${pow}`, ok(p.freshness) ? Math.pow(p.freshness, w) : NaN],
    ["Angle", p.angle ? "yes" : "none found", p.angle_factor],
    [`Sources (${ok(p.references) ? p.references : "not known"})`, "", p.reference_factor],
    ["Momentum", "", p.momentum],
    ["Trending lists", (p.trend_lists || []).map(listName).join(", "), ok(p.trend_factor) ? p.trend_factor : 1],
  ];
  if (ok(p.evergreen_factor) && p.evergreen_factor !== 1) steps.push(["Evergreen, so news comes first", "", p.evergreen_factor]);
  for (const st of steps) if (!ok(st[2])) { st[1] = "not known, counted as 1"; st[2] = 1; }
  let total = 1; for (const st of steps) total *= st[2];
  const raw = ok(c.raw_score) ? c.raw_score : total;
  if (total > 0 && Math.abs(raw / total - 1) > 0.01) steps.push(["Your saves and archives", "", raw / total]);
  const d = ok(p.grade_decades) ? p.grade_decades : 5;
  $("#scoreCalc").innerHTML = `<table>${steps.map((st, n) => `<tr><td class="op">${n ? "×" : ""}</td><td>${esc(st[0])}${st[1] ? `<small>${esc(st[1])}</small>` : ""}</td><td class="v">${num(st[2])}</td></tr>`).join("")}
    <tr class="eq"><td class="op">=</td><td>Raw score</td><td class="v">${esc(num(raw))}</td></tr></table>
    <p class="gradenote">Raw scores run from 1 down to tiny numbers, so the card shows <b>relevance</b> on a scale where every ${Number((1 / d).toFixed(2))} lower means ten times less relevant: 1 is a perfect story, ${Number((1 - 1 / d).toFixed(2))} is ten times less, ${Number((1 - 2 / d).toFixed(2))} a hundred times less. This one: <b>${esc(String(c.score))}</b>.</p>`;
  $(".howcalc").open = false;
  openSheet("#scoreSheet");
}
function openFit() {
  $('[data-picks="fit"]').innerHTML = `<button class="pick" data-p="" aria-pressed="${!S.fit}"><span class="lg" aria-hidden="true">${icon("i-feed")}</span>All</button>`
    + FIT_PLATS.map(p => pickHtml(p, S.fit === p)).join("");
  openSheet("#fitSheet");
}
function paintFit() {
  const b = $("#fitBtn"), m = $("#fitMark"); if (!b) return;
  b.setAttribute("aria-label", S.fit ? `Relevant for: ${name(S.fit)}` : "Relevant for: every platform");
  b.classList.toggle("on", !!S.fit);
  m.hidden = !S.fit; m.innerHTML = S.fit ? markOf(S.fit) : "";
}
function setFit(p) {
  S.fit = FIT_PLATS.includes(p) ? p : "";
  store.set("feed-fit", S.fit || null);
  paintFit(); closeSheets(); window.scrollTo({ top: 0 });
  load("feed");
}
const alsoSaved = c => c.saved_by && c.saved_by.length ? `<p class="quiet">also saved by ${esc(listNames(c.saved_by))}</p>` : "";
const shotLink = (c, label) => {
  const img = c.shot_url ? `<img src="${esc(shotSrc(c.shot_url))}" alt="" loading="lazy" decoding="async" draggable="false">` : "";
  const href = safeUrl(c.link);
  return href ? `<a class="shot" href="${esc(href)}" target="_blank" rel="noopener noreferrer" draggable="false" data-act="open" aria-label="${label}">${img}</a>`
    : `<div class="shot">${img}</div>`;
};
const isSaved = c => !!(c.saved_platforms && c.saved_platforms.length);
const saveBtn = c => `<button class="ic save ${isSaved(c) ? "saved-on" : ""}" data-act="save" aria-label="${isSaved(c) ? "Saved: change platforms" : "Save for a post"}">${icon("i-save")}</button>`;
const WRITING = (msg = "Writing the research…") => `<div class="writing" aria-live="polite"><i style="width:40%"></i><i></i><i style="width:85%"></i><i style="width:92%"></i><i style="width:60%"></i><p>${esc(msg)}</p></div>`;

function backBody(c) {
  let h = whyHtml(c) + rich(c.back_md);
  const rel = (c.related || []).filter(r => safeUrl(r.link));
  if (rel.length) {
    h += `<div class="related"><h3 class="sec sec-more">More posts on this</h3>${rel.map(r =>
      `<a href="${esc(safeUrl(r.link))}" target="_blank" rel="noopener noreferrer">${r.shot_url ? `<img src="${esc(shotSrc(r.shot_url))}" alt="" loading="lazy">` : ""}<span>${esc(r.headline || r.link)}</span></a>`).join("")}</div>`;
  }
  return h;
}

// A text field with the mic and a send arrow; used for Ask, Revise and "How should it sound?".
function micForm(cls, act, field, placeholder, max) {
  return `<form class="${cls}" data-act="${act}"><input name="${field}" placeholder="${esc(placeholder)}" aria-label="${esc(placeholder.replace(/…$/, ""))}" maxlength="${max}" autocomplete="off" enterkeyhint="send">`
    + (MIC.ok ? `<button type="button" class="ic mic" data-act="mic" aria-label="Say it instead">${icon("i-mic")}</button>` : "")
    + `<button class="ic" aria-label="Send">${icon("i-send")}</button></form>`;
}
const historyBtn = (h, platform, busy) => h && h.length > 1 && !busy
  ? `<button class="ic" data-act="history"${platform ? ` data-p="${esc(platform)}"` : ""} aria-label="Earlier versions" title="Earlier versions">${icon("i-history")}</button>` : "";

function feedCard(c) {
  const seen = !!c.seen;
  const digging = S.digs[c.id];
  return `<article class="card swipe ${seen ? "seen" : "unseen"}${S.asking[c.id] ? " asking" : ""}" data-id="${esc(c.id)}" data-c="feed"><div class="inner">
   <div class="face front">
     <h2 class="headline">${esc(c.headline)}</h2>
     ${shotLink(c, "Open original")}
     ${feedMeta(c)}
     ${alsoSaved(c)}
     ${digging ? `<p class="status">digging on ${esc(name(digging))}…</p>` : ""}
     <div class="bar">
       ${saveBtn(c)}
       ${fitBadges(c)}
       <span class="grow"></span>
       <i class="gi" aria-hidden="true"></i>
       ${c.score != null ? (S.fit && c.fits === false
         ? `<button class="scorenum" data-act="score" aria-label="Not made for ${esc(name(S.fit))}: see where it fits" title="Not made for ${esc(name(S.fit))}">–</button>`
         : `<button class="scorenum" data-act="score" aria-label="Relevance ${c.score.toFixed(2)}: see how it's worked out" title="How relevance is worked out">${c.score.toFixed(2)}</button>`) : ""}
       <button class="ic" data-act="archive" aria-label="Archive" title="Archive">${icon("i-archive")}</button>
       <button class="ic flip" data-act="flip" aria-label="Read the research">${icon("i-flip")}</button>
     </div>
   </div>
   <div class="face back ${c.back_md ? "" : "loading"}">
     ${WRITING()}
     <div class="scroll read"><div class="body">${c.back_md ? backBody(c) : ""}</div>
       <p class="progress" aria-live="polite">Looking into it…<i></i></p>
       ${micForm("askform needs-net", "ask", "q", "Ask about this…", 500)}
       <button class="digmore needs-net" data-act="dig">${icon("i-dig")}<span>Dig deeper on this</span></button></div>
     <div class="bar" style="position:relative">
       ${saveBtn(c)}
       ${historyBtn(c.research_history, null, S.asking[c.id] || c._flipping)}
       <span class="grow"></span>
       <button class="ic flip" data-act="flip" aria-label="Back to the post">${icon("i-flip")}</button>
     </div>
   </div></div></article>`;
}

function savedCard(c) {
  const plats = c.platforms || [];
  const drafts = c.drafts || {};
  let sel = S.savedSel[c.id];
  if (!plats.includes(sel)) sel = plats.find(p => drafts[p] || S.writing[`${c.id}:${p}`]);
  S.savedSel[c.id] = sel;
  const busy = sel && S.writing[`${c.id}:${sel}`];
  const d = sel && drafts[sel];
  const what = p => p === "instagram" ? "reel script" : "post";
  const buttons = plats.map(p => {
    const has = !!drafts[p], run = !!S.writing[`${c.id}:${p}`];
    const label = run ? `Writing the ${name(p)} ${what(p)}` : has ? `Show the ${name(p)} draft` : `Write the ${name(p)} ${what(p)}`;
    return `<button class="mk${has ? " has" : ""}${run ? " busy" : ""} needs-net" data-act="make" data-p="${esc(p)}" aria-pressed="${p === sel}" aria-label="${esc(label)}" title="${esc(label)}">${brand(p)}</button>`;
  }).join("");
  const unwritten = plats.some(p => !drafts[p] && !S.writing[`${c.id}:${p}`]);
  let body = "";
  if (busy) body = `<p class="writingline" aria-live="polite">Writing the ${esc(name(sel))} ${what(sel)}…</p><div class="draft-wrap">${WRITING("")}</div>`;
  else if (d) body = `<div class="draft md-draft" data-p="${esc(sel)}" contenteditable="true" spellcheck="true" aria-label="${esc(name(sel))} draft">${richDraft(d.text)}</div>
     <div class="draftbar"><button class="ic" data-act="copy" aria-label="Copy the ${esc(name(sel))} draft">${icon("i-copy")}</button>${historyBtn(d.history, sel)}</div>
     ${micForm("ask needs-net", "revise", "ins", "Tell it what to change", 400)}`;
  return `<article class="card" data-id="${esc(c.id)}" data-c="saved"><div class="inner"><div class="face front">
    <h2 class="headline">${esc(c.headline)}</h2>
    ${shotLink(c, "Open original")}
    ${metaLine({ ...c, platforms: Object.keys(c.platform_links || {}) })}
    ${c.note ? `<p class="quiet note">${esc(c.note)}</p>` : ""}
    ${alsoSaved(c)}
    ${unwritten ? `<label class="stylefield"><input name="style" data-style="${esc(c.id)}" value="${esc(S.styles[c.id] || "")}" placeholder="How should it sound? (optional)" aria-label="How should it sound?" maxlength="500" autocomplete="off">${MIC.ok ? `<button type="button" class="ic mic" data-act="mic" aria-label="Say it instead">${icon("i-mic")}</button>` : ""}</label>` : ""}
    <div class="makeplats" role="group" aria-label="Write for">${buttons}${!Object.keys(drafts).length && !busy ? '<span class="hint">Tap one to write it</span>' : ""}</div>
    ${body}
    <div class="bar">
      <span class="grow"></span>
      <i class="gi" aria-hidden="true"></i>
      <button class="ic saved-on" data-act="unsave" aria-label="Remove from saved">${icon("i-save")}</button>
    </div>
  </div></div></article>`;
}

// The whole follow card is one tap that opens the profile in a new tab.
// An archived post or account: its headline and screenshot, and Put back (or swipe it back).
function archivedCard(c, tab) {
  const href = safeUrl(c.link), p = (c.platforms || [])[0];
  const img = c.shot_url ? `<img src="${esc(shotSrc(c.shot_url))}" alt="" loading="lazy" decoding="async" draggable="false">` : "";
  return `<article class="card swipe archived" data-id="${esc(c.id)}" data-c="${tab}"><div class="face front">
    <h2 class="headline">${esc(c.headline)}</h2>
    ${href ? `<a class="shot" href="${esc(href)}" target="_blank" rel="noopener noreferrer" draggable="false" aria-label="Open the original">${img}</a>` : `<div class="shot">${img}</div>`}
    ${tab === "feed" ? metaLine(c) : `<div class="meta">${p ? `<span>${brand(p)}${esc(name(p))}</span>` : ""}${c.stats ? `<span>${esc(c.stats)}</span>` : ""}</div>`}
    <div class="bar"><span class="grow"></span><button class="putback" data-act="unarchive">${icon("i-unarchive")}<span>Put back</span></button></div>
  </div></article>`;
}
// Swipe it left or right to archive it; in the archive, swipe it (or tap Put back) to bring it back.
function followCard(c) {
  const href = safeUrl(c.link), p = (c.platforms || [])[0];
  const img = `<img src="${esc(shotSrc(c.shot_url))}" alt="" loading="lazy" decoding="async" draggable="false">`;
  if (S.arch.follow) return archivedCard(c, "follow");
  const inner = `<div class="face front">
    <h2 class="headline">${esc(c.headline)}</h2>
    <div class="shot">${img}</div>
    <div class="meta">${p ? `<span>${brand(p)}${esc(name(p))}</span>` : ""}${c.stats ? `<span>${esc(c.stats)}</span>` : ""}</div>
    ${c.back_md ? `<p class="why">${esc(c.back_md)}</p>` : ""}
  </div>`;
  return href
    ? `<a class="card swipe followcard" href="${esc(href)}" target="_blank" rel="noopener noreferrer" draggable="false" data-id="${esc(c.id)}" data-c="follow" aria-label="Open ${esc(c.headline)}'s profile">${inner}</a>`
    : `<article class="card swipe followcard" data-id="${esc(c.id)}" data-c="follow">${inner}</article>`;
}

// ---------------------------------------------------------------- lists
const EMPTY = {
  going: ["The research is running", "Your stories will show up here when it's done. You can close this page; just keep the Mac awake.", "See how it's going"],
  feed: ["Nothing here yet", "Start the research and today's stories will show up here.", "Start research"],
  saved: ["Nothing saved yet", "Tap the bookmark on a feed card to keep it for a post."],
  follow: ["No one new to follow", "Find more to get the next 20 accounts."],
  archive: ["Nothing archived", "Tap Archive on a post, or swipe an account sideways, to archive it."],
};
// ---------------------------------------------------------------- the feed: every day, a page at a time
// Newest day first, each day in its ranked order. 20 cards load first; once the 10th from the end
// is on screen, the next 10 load.
const FIRST_PAGE = 20, NEXT_PAGE = 10;
const cardDay = c => (c.meta && c.meta.day) || "";
function dayName(day) {
  if (day === utcDay()) return "Today";
  if (day === utcDay(new Date(Date.now() - 864e5))) return "Yesterday";
  const d = new Date(day + "T12:00:00Z");
  return isNaN(d) ? day : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
}
const daySep = day => `<div class="daysep" role="separator" aria-label="${esc(dayName(day))}"><span>${esc(dayName(day))}</span></div>`;
// With "Relevant for" set: the stories for that platform come first, then "More stories" fills in.
const fillSep = () => `<div class="fillsep" role="separator"><b>More stories</b><span>Under the bar for ${esc(name(S.fit))}, or made for another platform</span></div>`;
function feedHtml(cards, prevDay, prevFill = false) {
  let out = "", last = prevDay, filling = prevFill;
  for (const c of cards) {
    // one edition per day, newest first: a date line opens each day; "More stories" fills in within it
    if (cardDay(c) !== last) { out += daySep(cardDay(c)); last = cardDay(c); filling = false; }
    if (c.fill && !filling) { out += fillSep(); filling = true; }
    out += S.arch.feed ? archivedCard(c, "feed") : feedCard(c);
  }
  return out;
}
const moreIO = "IntersectionObserver" in window ? new IntersectionObserver(es => {
  if (es.some(e => e.isIntersecting || e.boundingClientRect.top < 0)) loadMore();   // on screen, or already scrolled past
}, { rootMargin: "0px 0px 200px 0px" }) : null;
// Scrolled past: a feed card that was at least half on screen and then left through the top is seen.
const passIO = "IntersectionObserver" in window ? new IntersectionObserver(es => {
  for (const e of es) {
    const el = e.target;
    if (e.isIntersecting && e.intersectionRatio >= .5) {
      if (!el._onT && !el._wasOn) el._onT = setTimeout(() => { el._wasOn = true; el._onT = null; }, 1000);
      continue;
    }
    clearTimeout(el._onT); el._onT = null;            // under a second on screen: a fling, not a read
    if (!e.isIntersecting && el._wasOn && e.boundingClientRect.bottom <= (e.rootBounds ? e.rootBounds.top : 0) + 1) {
      passIO.unobserve(el);
      if (S.tab !== "feed" || S.arch.feed || document.hidden) continue;
      const c = findCard("feed", el.dataset.id);
      if (c && !c.seen) { markSeen(c); c.seen = true; el.classList.replace("unseen", "seen"); }
    }
  }
}, { threshold: [0, .5] }) : null;
function watchPass() {
  if (!passIO || S.arch.feed) return;
  for (const el of $$("#feedList .card.unseen")) if (!el._passing) { el._passing = true; passIO.observe(el); }
}
function watchMore() {
  watchPass();
  if (!moreIO) return;
  moreIO.disconnect();
  if (!S.feedMore) return;
  const all = $$("#feedList .card");
  const at = all[Math.max(0, all.length - NEXT_PAGE)], last = all[all.length - 1];
  if (at) moreIO.observe(at);
  if (last && last !== at) moreIO.observe(last);   // a fast scroll can jump past the 10th-from-end card
}
async function loadMore() {
  if (S.feedLoading || !S.feedMore || !profile) return;
  S.feedLoading = true;
  const q = new URLSearchParams({ c: "feed", offset: String(S.cards.feed.length), limit: String(NEXT_PAGE) });
  if (S.arch.feed) q.set("archived", "1");
  if (S.fit) q.set("fit", S.fit);
  if (S.feedSince) q.set("since", S.feedSince);
  try {
    const data = await api("/api/cards?" + q);
    const got = (Array.isArray(data) ? data : []).filter(c => !findCard("feed", c.id));
    S.feedMore = (Array.isArray(data) ? data.length : 0) >= NEXT_PAGE;
    if (got.length) {
      const lastCard = S.cards.feed[S.cards.feed.length - 1];
      const prev = lastCard ? cardDay(lastCard) : null, prevFill = !!(lastCard && lastCard.fill);
      S.cards.feed.push(...got);
      catchUp(got);
      const el = $("#feedList"), tmp = document.createElement("div");
      tmp.innerHTML = feedHtml(got, prev, prevFill);
      el.append(...tmp.childNodes);
      paintMarks();
    }
  } catch { /* offline or the laptop is away: try again on the next scroll */ }
  finally { S.feedLoading = false; watchMore(); }
}

const emptyHtml = (t, b, go) => `<div class="empty"><b>${esc(t)}</b>${esc(b)}${go ? `<button class="go needs-net" data-act="refresh">${esc(go)}</button>` : ""}</div>`;
const LIST = { feed: "#feedList", saved: "#savedList", follow: "#followList" };

function render(tab) {
  const el = $(LIST[tab]); const cards = S.cards[tab];
  if (!cards.length) {
    const fitEmpty = tab === "feed" && S.fit && !S.arch.feed ? [`Nothing for ${name(S.fit)} yet`, "No story in the feed fits it. Pick All to see everything."] : null;
    const going = tab === "feed" && Object.values(S.jobs).some(x => x.kind === "refresh");
    el.dataset.going = going ? "1" : "";
    el.innerHTML = emptyHtml(...(fitEmpty || (S.arch[tab] ? EMPTY.archive : going ? EMPTY.going : EMPTY[tab]))); return;
  }
  if (tab === "feed") {
    el.innerHTML = feedHtml(cards, null);
    $("#feed").classList.remove("wide");
    watchMore();
  } else el.innerHTML = cards.map(tab === "saved" ? savedCard : followCard).join("");
  paintMarks();
}
function rerenderCard(tab, id) {
  const c = S.cards[tab].find(x => x.id === id); const old = $(`${LIST[tab]} .card[data-id="${CSS.escape(id)}"]`);
  if (!c || !old) return;
  const flipped = old.classList.contains("flipped");
  const tmp = document.createElement("div");
  tmp.innerHTML = tab === "feed" ? feedCard(c) : tab === "saved" ? savedCard(c) : followCard(c);
  const nu = tmp.firstElementChild;
  if (flipped) nu.classList.add("flipped");
  const h = $(".inner", old)?.style.height;
  if (h) $(".inner", nu).style.height = h;
  if (sizer && flipped) sizer.unobserve($(".back .scroll", old));
  old.replaceWith(nu);
  if (flipped && tab === "feed") { sizeCard(nu); if (sizer) sizer.observe($(".back .scroll", nu)); }
  paintMarks();
}

async function load(tab = S.tab) {
  if (tab === "status") return loadStatus();
  if (tab === "about") return loadAbout();
  const el = $(LIST[tab]);
  if (!profile) return;
  const q = new URLSearchParams({ c: tab });
  if (tab === "feed") {
    // the order is fixed at this moment: what they read while scrolling keeps its place on the next pages
    S.feedSince = new Date().toISOString();
    q.set("offset", "0"); q.set("limit", String(FIRST_PAGE)); q.set("since", S.feedSince); S.feedMore = true;
    if (S.fit) q.set("fit", S.fit);
  }
  const f = S.filters[tab]; if (f && f.size) q.set("f", [...f].join(","));
  if (S.arch[tab]) q.set("archived", "1");
  try {
    const data = await api("/api/cards?" + q);
    S.cards[tab] = Array.isArray(data) ? data : (data && data.cards) || [];
    if (S.arch[tab] && S.cards[tab].some(c => !(c.actions || []).includes("unarchive"))) {
      S.cards[tab] = [];     // an older laptop server ignores ?archived=1 and sends the normal list
      el.innerHTML = emptyHtml("The laptop is running an older feed", "Restart ./feed serve on the Mac to see your archive.");
      return;
    }
    if (tab === "feed") { S.feedMore = S.cards.feed.length >= FIRST_PAGE; catchUp(S.cards.feed); }
    render(tab);
  } catch (e) {
    if (e.status === 401 || e.status === 403) { el.innerHTML = emptyHtml("Open the link with its key", "This page needs the link from the laptop, the one ending in ?t=…"); askKey(); }
    else if (e.status === 400 && /profile/i.test(e.message)) openProfiles(true);
    else el.innerHTML = emptyHtml("Can't reach the laptop", navigator.onLine ? "The feed loads from the laptop. Check it's awake and the app is running." : "You're offline and this day isn't saved on this phone yet.");
  }
}

// ---------------------------------------------------------------- about you: who the research is for
let aboutDirty = false;           // typed but not saved: a reload of the tab must not wipe it
function showAbout(a) { $("#aboutList").innerHTML = aboutHtml(a); aboutDirty = false; }
async function loadAbout() {
  if (!TOKEN || aboutDirty) return;
  try { const a = await api("/api/about"); if (!aboutDirty) showAbout(a); }
  catch (e) { $("#aboutList").innerHTML = emptyHtml("Can't open About you", e.message || "Check the laptop is awake and the app is running."); }
}
async function saveAbout(body, done) {
  const buttons = $$("#aboutForm button");
  buttons.forEach(b => b.disabled = true);
  try { showAbout(await api("/api/about", body)); toast(done); }
  catch (e) { toast(e.message || "It wasn't saved. Try again."); buttons.forEach(b => b.disabled = false); }
}
document.addEventListener("input", e => { if (e.target.closest && e.target.closest("#aboutForm")) aboutDirty = true; });
document.addEventListener("submit", e => {
  if (e.target.id !== "aboutForm") return;
  e.preventDefault();
  const f = new FormData(e.target);
  saveAbout({ who: f.get("who"), more: f.get("more"), less: f.get("less"), subjects: f.get("subjects"), ai_sources: f.has("ai_sources") },
    "Saved. Your next Refresh uses it.");
});

// ---------------------------------------------------------------- status: the research accounts
let statusTimer;
function showStatus(d) {
  $("#statusList").innerHTML = accountsHtml(d);
  $$('[data-tab="status"]').forEach(b => b.classList.toggle("needs-you", accountsNeedYou(d)));
  clearTimeout(statusTimer);        // a window is open on the Mac: watch for it to finish
  if (d.login && d.login.status === "running") statusTimer = setTimeout(loadStatus, 2500);
}
async function loadStatus() {
  if (!TOKEN) return;
  try { showStatus(await api("/api/accounts")); }
  catch (e) {
    clearTimeout(statusTimer);
    if (S.tab !== "status") return;
    $("#statusList").innerHTML = e.status === 403 ? emptyHtml("Open the link with its key", "This page needs the link from the laptop, the one ending in ?t=…")
      : e.status ? emptyHtml("Can't load the accounts", "Restart ./feed serve on the Mac, then try again.")
      : emptyHtml("Can't reach the laptop", "Check it's awake and the feed is running.");
  }
}
async function login(platform) {
  try { showStatus(await api("/api/accounts/login", { platform })); toast(`Opening ${name(platform)} in Chrome`); }
  catch (e) { toast(e.status ? e.message : "Can't reach the laptop"); }
}

// ---------------------------------------------------------------- actions
const cardOf = el => { const a = el.closest(".card"); return a && { el: a, tab: a.dataset.c, c: S.cards[a.dataset.c].find(x => x.id === a.dataset.id) }; };
function markSeen(c) {
  if (!c || c.seen || S.seenSent.has(c.id)) return;
  S.seenSent.add(c.id);
  mark({ collection: "feed", id: c.id, action: "seen", day: (c.meta && c.meta.day) || utcDay() });
}

// Phone: the back is an opaque page laid over the front. When flipped, the card grows to the
// back's full height (animated), so a vertical swipe always scrolls the page and the next card
// follows the end of the back. Desktop lays the back beside the card and needs none of this.
const phone = () => !matchMedia("(min-width: 900px)").matches;
function sizeCard(el) {
  const inner = $(".inner", el), front = $(".front", el), back = $(".back", el);
  if (!inner || !back) return;
  if (!phone()) { inner.style.height = ""; return; }
  // measure the back's own rows (its blurred wash is scaled past the edge, so scrollHeight would creep)
  const rows = [...back.children].filter(n => getComputedStyle(n).display !== "none");
  const content = rows.reduce((h, n) => h + n.offsetHeight, 2);
  const target = el.classList.contains("flipped") ? Math.max(front.offsetHeight, content) : front.offsetHeight;
  if (!inner.style.height) inner.style.height = inner.offsetHeight + "px"; // start the animation from where it is
  requestAnimationFrame(() => { inner.style.height = target + "px"; });
  if (!el.classList.contains("flipped")) setTimeout(() => { if (!el.classList.contains("flipped")) inner.style.height = ""; }, 750);
}
const sizer = "ResizeObserver" in window ? new ResizeObserver(es => {
  for (const e of es) { const card = e.target.closest(".card"); if (card && card.classList.contains("flipped")) sizeCard(card); }
}) : null;
addEventListener("resize", () => $$("#feedList .card").forEach(c => { if (c.classList.contains("flipped")) sizeCard(c); else $(".inner", c) && ($(".inner", c).style.height = ""); }));
// Phone: a physical turn (keyframes in feed.css); the class is dropped when it ends, the end state is .flipped.
const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
function turn(el, on) {
  if (el._turnDone) el._turnDone();        // finish a turn still running (drops its listener and timer)
  el.classList.remove("turn-in", "turn-out");
  if (phone() && !reduced()) {
    void el.offsetWidth;                      // restart the animation if a turn is already running
    el.classList.add("turning", on ? "turn-in" : "turn-out");
    const inner = $(".inner", el), done = () => {
      clearTimeout(el._turnT); inner && inner.removeEventListener("animationend", end);
      el.classList.remove("turning", "turn-in", "turn-out");
    };
    const end = e => { if (e.target === inner && /^turn(In|Out)$/.test(e.animationName)) done(); };
    el._turnDone = done;
    if (inner) inner.addEventListener("animationend", end);
    clearTimeout(el._turnT);
    el._turnT = setTimeout(done, 1000);        // fallback if animationend never comes
  }
  el.classList.toggle("flipped", on);
}
function flip(k) {
  const { el, c } = k;
  const on = !el.classList.contains("flipped");
  turn(el, on);
  sizeCard(el);
  if (sizer) on ? sizer.observe($(".back .scroll", el)) : sizer.unobserve($(".back .scroll", el));
  if (!on) {
    if (el.getBoundingClientRect().top < 0) el.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    return;
  }
  markSeen(c);
  if (c.back_md) scheduleRead(c.id);
  if (!phone()) setTimeout(() => el.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }), 720);
  if (!c.back_md) writeBack(k);
}
async function writeBack({ el, c }) {
  const msg = $(".back .writing p", el);
  if (c._flipping) return;
  if (!navigator.onLine) { msg.textContent = "Needs connection: the research is written on the laptop."; return; }
  c._flipping = true; msg.textContent = "Writing the research…";
  const j = await startJob({ kind: "flip", day: (c.meta && c.meta.day) || utcDay(), id: c.id }, { target: c.id });
  if (!j) { c._flipping = false; msg.textContent = "Couldn't start writing. Flip again to retry."; return; }
  paintMarks();
  watch(j, r => afterFlip(c.id, r));
}
async function afterFlip(id, r) {
  const c = findCard("feed", id); if (c) c._flipping = false;
  if (failed(r)) {
    const m = $(".back .writing p", cardEl("feed", id) || document.createElement("div"));
    if (m) m.textContent = `Couldn't write it${r.error ? `: ${r.error}` : ""}. Flip again to retry.`;
    paintMarks(); return;
  }
  if (stopped(r)) {
    const m = $(".back .writing p", cardEl("feed", id) || document.createElement("div"));
    if (m) m.textContent = "Stopped before it was written. Flip again to retry.";
    paintMarks(); return;
  }
  await refreshCard("feed", id);
  const now = findCard("feed", id);
  if (now && !now.back_md && typeof r.text === "string" && r.text.trim()) { now.back_md = r.text; rerenderCard("feed", id); }
  researchReady(id);
}
// A flip or an ask finished: mark it new, and say so once unless they are looking at it.
function researchReady(id) {
  const c = findCard("feed", id); if (!c || !c.back_md) return;
  BOOK.ready(readKey(me(), id));
  const el = cardEl("feed", id);
  const looking = () => { const e = cardEl("feed", id); return !!e && e.classList.contains("flipped") && S.tab === "feed" && onScreen(e); };
  if (looking()) scheduleRead(id);
  else toast("Research ready", c.headline, () => openResearch(id), {
    key: `research:${id}`, stale: () => { const n = findCard("feed", id); return !n || rState(n) === "read" || looking(); } });
  paintMarks();
}

function openSheet(id) {
  $("#scrim").hidden = false;
  const s = $(id); s.classList.add("on");
  setTimeout(() => ($(".pick, .person, input", s) || $("button", s))?.focus({ preventScroll: true }), 60);
}
function closeSheets(force) {
  if (!force && $("#profileSheet").classList.contains("on") && !profile) return;
  if (!force && $("#keySheet").classList.contains("on")) return;
  $$(".sheet.on").forEach(s => s.classList.remove("on")); $("#scrim").hidden = true;
}
const pickHtml = (p, pressed) => `<button class="pick" data-p="${p}" aria-pressed="${pressed}"><span class="lg" aria-hidden="true">${markOf(p)}</span>${esc(name(p))}</button>`;

function openSave(k) {
  S.sheetFor = k;
  const cur = k.c.saved_platforms || [];
  $('[data-picks="save"]').innerHTML = SAVE_PLATS.map(p => pickHtml(p, cur.includes(p))).join("");
  $("#saveNote").value = k.c.note || "";
  syncSaveBtn(); openSheet("#saveSheet");
}
function syncSaveBtn() {
  const any = $$('[data-picks="save"] .pick[aria-pressed="true"]').length;
  const was = S.sheetFor && isSaved(S.sheetFor.c);
  const b = $('[data-act="save-done"]'); b.disabled = !any && !was; b.textContent = !any && was ? "Remove from saved" : "Save";
}
async function saveDone() {
  const k = S.sheetFor; if (!k) return;
  const platforms = $$('[data-picks="save"] .pick[aria-pressed="true"]').map(b => b.dataset.p);
  const note = $("#saveNote").value.trim();
  closeSheets();
  const day = (k.c.meta && k.c.meta.day) || utcDay();
  const body = platforms.length ? { collection: "feed", id: k.c.id, action: "save", platforms, note, day }
    : { collection: "feed", id: k.c.id, action: "unsave", day };
  if (!(await mark(body))) return;
  k.c.saved_platforms = platforms; k.c.note = note;
  markSeen(k.c);
  rerenderCard("feed", k.c.id);
  toast(platforms.length ? `Saved for ${listNames(platforms.map(name))}` : "Removed from saved");
}

function openDig(k) {
  S.sheetFor = k || null;
  $("#digTitle").textContent = k ? "Dig deeper on this, on" : "Dig deeper on";
  $('[data-picks="dig"]').innerHTML = DIG_PLATS.map(p => pickHtml(p, false)).join("");
  const q = $("#digQuery"); q.value = "";
  q.placeholder = k ? "What to look for (optional)" : "What to look for";
  showRunning(); syncDigBtn(); openSheet("#digSheet");
}
function syncDigBtn() {
  const p = $('[data-picks="dig"] .pick[aria-pressed="true"]');
  $('[data-act="dig-done"]').disabled = !p || (!S.sheetFor && !$("#digQuery").value.trim());
}
async function digDone() {
  const p = $('[data-picks="dig"] .pick[aria-pressed="true"]'); if (!p) return;
  const platform = p.dataset.p, query = $("#digQuery").value.trim(), k = S.sheetFor;
  const body = { kind: "dig", platform, day: k ? (k.c.meta && k.c.meta.day) || utcDay() : utcDay() };
  if (k) body.topic_id = k.c.id;
  if (query) body.query = query;
  closeSheets();
  const j = await startJob(body, { platform, target: k && k.c.id });
  if (!j) return;
  if (k) { S.digs[k.c.id] = platform; rerenderCard("feed", k.c.id); }
  toast(`Digging on ${name(platform)}. New cards appear when it's done.`);
  watch(j, r => afterDig(j, r));
}
function afterDig(j, r) {
  if (j.target) delete S.digs[j.target];
  toast(failed(r) ? `The dig on ${name(j.platform)} stopped${r.error ? `: ${r.error}` : ""}`
    : stopped(r) ? `The dig on ${name(j.platform)} was stopped` : r && r.note ? `Dig on ${name(j.platform)}: ${r.note}` : `Dig on ${name(j.platform)} finished`);
  load("feed");
}

// How the last run went: a dot on refresh when it can be continued or repaired, and the choices behind it.
let lastRun = null;
async function loadLastRun() {
  if (!TOKEN) return null;
  try { lastRun = await api("/api/run/last"); } catch { lastRun = null; }     // an older server: only Start
  markRefresh();
  return lastRun;
}
function markRefresh() {
  const busy = Object.values(S.jobs).some(x => x.kind === "refresh");
  $("#refresh").classList.toggle("needs-you", S.tab === "feed" && !busy && !!lastRun && (lastRun.can_continue || lastRun.can_repair));
}
async function askRun() {
  const c = runChoices(await loadLastRun());
  $("#runTitle").textContent = c.title; $("#runText").textContent = c.text;
  $("#runButtons").innerHTML = c.buttons.map((b, i) => `<button class="done needs-net${i ? " second" : ""}" data-act="${b.act}">${esc(b.label)}</button>`).join("");
  $("#runSheet").setAttribute("aria-label", c.title);
  openSheet("#runSheet");
}
async function longJob(kind, mode) {
  const running = Object.values(S.jobs).find(x => x.kind === kind);
  if (running) return;
  const j = await startJob(kind === "refresh" ? mode ? { kind, mode } : { kind, day: utcDay() } : { kind }, mode ? { mode } : {});
  if (j) watch(j, r => afterLong(kind, r));
}
async function afterLong(kind, r) {
  const l = kind === "refresh" ? await loadLastRun() : null;
  if (l && l.can_continue && !(r && r.status === "stopped")) { toast("The run stopped early", "Tap refresh to continue it"); return load("feed"); }
  if (l && l.can_repair && !failed(r) && !stopped(r)) { toast(`Finished, but ${l.failed} part${l.failed === 1 ? "" : "s"} failed`, "Tap refresh to repair"); return load("feed"); }
  if (failed(r)) toast(`${kind === "refresh" ? "The research run" : "Find more"} stopped${r.error ? `: ${r.error}` : ""}`);
  else if (r && r.status === "stopped") toast("Stopped");
  else if (r && r.note) toast(r.note);
  else toast(kind === "refresh" ? "Research is up to date" : "New people to follow");
  load(kind === "refresh" ? "feed" : "follow");
}
// ---- the run's progress sheet: tap the spinning refresh (or "researching since…") while a run is going
const elapsed = h => { if (!(h >= 0)) return ""; const m = Math.round(h * 60); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`; };
const SRC_NAMES = { rss: "RSS feeds", web: "News sites", "web-news": "news sites", github: "GitHub trending", newsletter: "Newsletters" };
const srcName = p => SRC_NAMES[p] || name(p);
function openProgress() {
  const j = Object.values(S.jobs).find(x => x.kind === "refresh"); if (!j) return;
  S.progFor = j; const b = $("#progStop"); b.classList.remove("armed"); b.textContent = "Stop the run"; b.hidden = false;
  $("#progTitle").textContent = "Research in progress";
  $("#progLine").textContent = `Started at ${hhmm(j.started)}. Checking where it is…`;
  $("#progTime").hidden = true; $("#progBody").innerHTML = "";
  openSheet("#progSheet"); pollProgress();
}
function progressHtml(r) {
  const steps = (r.steps || []).map(st => {
    const rounds = st.rounds && st.rounds.length
      ? `<div class="rounds">${st.rounds.map(x => `<span class="s-${esc(x.status)}" title="Round ${x.n}: ${esc(x.status)}">R${x.n}</span>`).join("")}</div>` : "";
    const label = { done: "Done", active: "Now", pending: "Next", skipped: "Not run" }[st.status] || "";
    return `<li class="s-${esc(st.status)}"><i class="mk" aria-hidden="true"></i><b>${esc(st.title)}${st.status === "active" ? `<span class="now">now</span>` : ""}</b>`
      + `${st.detail ? `<small>${esc(st.detail.replace(/web-news/g, "news sites"))}</small>` : ""}${rounds}<span class="sr">${esc(label)}</span></li>`;
  }).join("");
  const side = r.side && r.side.status === "active"
    ? `<div class="alongside">Alongside: ${esc(r.side.title.toLowerCase())}<small>${esc(r.side.detail)}</small></div>` : "";
  const plats = (r.platforms || []).filter(p => p.posts || p.status === "skipped" || p.status === "rate limited");
  const ptable = plats.length ? `<div class="ptable"><span class="h" style="text-align:left">Source</span><span class="h">Posts</span><span class="h">Status</span>`
    + plats.map(p => `<b style="font-weight:400">${esc(srcName(p.platform))}</b><span>${esc((p.posts || 0).toLocaleString())}</span>`
      + `<em class="${p.status === "rate limited" ? "warn" : ""}">${esc(p.status === "done" ? "swept" : p.status || "")}</em>`).join("") + `</div>` : "";
  const st = r.stories || {}, tgt = st.target || 30;
  const goals = ["x", "linkedin", "instagram"].map(p => {
    const n = (st.above_bar || {})[p] || 0, fit = (st.fit || {})[p] || 0;
    return `<div class="goal${n >= tgt ? " met" : ""}"><p class="grow"><b>${esc(name(p))}</b><span>${n} of ${tgt}${fit > n ? ` · ${fit} fit` : ""}</span></p>`
      + `<p class="gbar" role="img" aria-label="${n} of ${tgt} strong stories for ${esc(name(p))}"><span style="width:${Math.min(100, Math.round(n / tgt * 100))}%"></span></p></div>`;
  }).join("");
  const notes = (r.notes || []).slice(0, 4);
  return `${activityHtml(r.activity)}<h3 class="sec">Steps</h3><ol class="steps">${steps}</ol>${side}`
    + `<h3 class="sec">Strong stories so far</h3>${goals}<p class="progline" style="margin-top:2px">${esc(String(st.total || 0))} stories found, ${esc(String(st.judged || 0))} judged. A story counts as strong once it clears the bar for that platform.</p>`
    + `<h3 class="sec">Collected so far: ${esc((r.posts_total || 0).toLocaleString())} posts</h3>${ptable}`
    + (notes.length ? `<h3 class="sec">What happened</h3><ul class="prognotes">${notes.map(n => `<li><time>${esc(hhmm(n.at))}</time>${esc(n.text)}</li>`).join("")}</ul>` : "");
}
async function pollProgress() {
  const sh = $("#progSheet"); if (!sh.classList.contains("on")) return;
  const j = S.progFor, live = j && S.jobs[j.id];
  let r = null;
  try { r = await api("/api/run?day=" + encodeURIComponent(j.day || utcDay())); }
  catch (e) {
    if (e.status === 404 || (e.status === 400 && /Unknown|Not found/i.test(e.message || ""))) {
      // a server started before progress tracking existed: say so, keep the stop button working
      const mins = Math.max(0, Math.round((Date.now() / 1000 - j.started) / 60));
      $("#progLine").textContent = `Started at ${hhmm(j.started)}, ${elapsed(mins / 60)} so far. It's running on the Mac.`;
      $("#progBody").innerHTML = `<p class="progline">This Mac's feed started before step-by-step progress was added. Once this run finishes, restart ./feed serve on the Mac and the next run will show its steps here.</p>`;
      $("#progStop").hidden = !live;
      if (live) setTimeout(pollProgress, 30000);
      return;
    }
  }
  if (r) {
    const L = r.limits || {};
    const h = r.elapsed_hours ?? (Date.now() / 1000 - j.started) / 3600;
    const fixing = j.mode === "repair", finished = !live || (r.ended && !fixing);
    $("#progTitle").textContent = finished ? "Research finished" : fixing ? "Repairing the run" : "Research in progress";
    $("#progLine").textContent = fixing && live ? `Started at ${hhmm(j.started)}. ${r.to_repair == null ? "" : r.to_repair ? `${r.to_repair} failed part${r.to_repair === 1 ? "" : "s"} left.` : "Nothing left to retry: finishing up."}`
      : r.started == null
      ? `Started at ${hhmm(j.started)}. Getting set up…`
      : `Started at ${hhmm(r.started)}, ${elapsed(h)} so far${L.hours && !finished ? `. It stops by ${L.hours} h at the latest.` : "."}`;
    const tb = $("#progTime");
    tb.hidden = !(L.hours > 0) || !!finished || fixing;
    if (L.hours > 0) $("i", tb).style.width = `${Math.min(100, Math.round(h / L.hours * 100))}%`;
    $("#progBody").innerHTML = progressHtml(r);
  }
  $("#progStop").hidden = !live;
  if (live) setTimeout(pollProgress, document.hidden ? 15000 : 5000);
}
function stopRun() {
  const b = $("#progStop");
  if (!b.classList.contains("armed")) {   // a run takes hours: ask for a second tap
    b.classList.add("armed"); b.textContent = "Tap again to stop it";
    clearTimeout(b._t); b._t = setTimeout(() => { b.classList.remove("armed"); b.textContent = "Stop the run"; }, 4000);
    return;
  }
  clearTimeout(b._t); b.classList.remove("armed"); b.textContent = "Stopping…"; b.disabled = true;
  stopJob().finally(() => { b.disabled = false; });
}
async function stopJob() {
  const kind = S.tab === "follow" ? "followmore" : "refresh";
  const j = Object.values(S.jobs).find(x => x.kind === kind); if (!j) return;
  if (needsNet()) return;
  try { await api("/api/job/stop", { job: j.id }); toast("Stopping…"); } catch (e) { toast(`Couldn't stop: ${e.message}`); }
}

async function draftJob(k, kind, platform, extra) {
  const key = `${k.c.id}:${platform}`; if (S.writing[key]) return;
  S.writing[key] = true;
  const body = { kind, id: k.c.id, platform, ...extra };
  const j = await startJob(body, { target: k.c.id, platform });
  if (!j) { delete S.writing[key]; return; }
  S.savedSel[k.c.id] = platform; rerenderCard("saved", k.c.id);
  closeHistoryFor("draft", k.c.id, platform);
  watch(j, r => afterDraft(key, r));
}
async function afterDraft(key, r) {
  delete S.writing[key];
  const [id, platform] = [key.slice(0, key.lastIndexOf(":")), key.slice(key.lastIndexOf(":") + 1)];
  closeHistoryFor("draft", id, platform);
  if (failed(r)) { toast(`Couldn't write it${r.error ? `: ${r.error}` : ""}`); await load("saved"); return; }
  if (stopped(r)) { await load("saved"); paintMarks(); return; }
  await load("saved");
  const c = findCard("saved", id); if (!c || !(c.drafts || {})[platform]) return;
  BOOK.ready(readKey(me(), id, platform));
  const d = $(`.draft[data-p="${CSS.escape(platform)}"]`, cardEl("saved", id) || document.createElement("div"));
  const dEl = () => $(`.draft[data-p="${CSS.escape(platform)}"]`, cardEl("saved", id) || document.createElement("div"));
  if (!(S.tab === "saved" && onScreen(d))) toast("Draft ready", `${name(platform)} · ${c.headline}`, () => openDraft(id, platform), {
    key: `draft:${id}:${platform}`,
    stale: () => { const n = findCard("saved", id); return !n || !(n.drafts || {})[platform] || dState(n, platform) === "read" || (S.tab === "saved" && onScreen(dEl())); } });
  paintMarks();
}

// ---------------------------------------------------------------- ask about this (card back)
async function ask(k, question) {
  const { c } = k;
  if (S.asking[c.id]) return toast("Already answering a question on this card");
  S.asking[c.id] = true;
  const clicked = Date.now() / 1000;
  const j = await startJob({ kind: "ask", day: (c.meta && c.meta.day) || utcDay(), id: c.id, question }, { target: c.id });
  if (!j) { delete S.asking[c.id]; return; }
  if (j.started && j.started < clicked - 1) toast("Already answering a question on this card");
  const el = cardEl("feed", c.id) || k.el;
  el.classList.add("asking");
  const inp = $(".askform input", el); if (inp && !(j.started < clicked - 1)) inp.value = "";
  rerenderCard("feed", c.id);           // hides the history button while it runs
  const now = cardEl("feed", c.id); if (now) { now.classList.add("asking"); sizeCard(now); }
  if (H.c && H.c.id === c.id && H.kind === "research") closeSheets();
  watch(j, r => afterAsk(c.id, r));
}
async function afterAsk(id, r) {
  delete S.asking[id];
  const el = cardEl("feed", id);
  if (el) { el.classList.remove("asking"); sizeCard(el); }
  closeHistoryFor("research", id);
  if (failed(r)) { toast(`Couldn't answer that${r.error ? `: ${r.error}` : ""}`); rerenderCard("feed", id); return; }
  if (stopped(r)) { rerenderCard("feed", id); paintMarks(); return; }
  await refreshCard("feed", id);
  const nu = cardEl("feed", id);
  if (nu) { nu.classList.add("fresh"); setTimeout(() => nu.classList.remove("fresh"), 800); requestAnimationFrame(() => sizeCard(nu)); }
  researchReady(id);
}
const cardEl = (tab, id) => $(`${LIST[tab]} .card[data-id="${CSS.escape(id)}"]`);
// An open "Earlier versions" sheet for text that just changed is out of date: close it.
function closeHistoryFor(kind, id, platform) {
  if ($("#histSheet").classList.contains("on") && H.kind === kind && H.c && H.c.id === id && (!platform || H.platform === platform)) closeSheets();
}
const historyBusy = () => H.kind === "research" ? !!(S.asking[H.c.id] || H.c._flipping) : !!S.writing[`${H.c.id}:${H.platform}`];
// Fetch one tab again and redraw a single card in place (keeps it flipped).
async function refreshCard(tab, id) {
  const q = new URLSearchParams({ c: tab });
  if (tab === "feed") { const c = findCard("feed", id); q.set("day", (c && c.meta && c.meta.day) || utcDay()); }
  try {
    const fresh = await api("/api/cards?" + q);
    const nu = (Array.isArray(fresh) ? fresh : []).find(x => x.id === id);
    const i = S.cards[tab].findIndex(x => x.id === id);
    if (nu && i >= 0) { S.cards[tab][i] = nu; rerenderCard(tab, id); }
  } catch {}
}

// ---------------------------------------------------------------- earlier versions
const H = { kind: null, c: null, platform: null, index: null, current: null };
function openHistory(k, platform) {
  if (platform ? S.writing[`${k.c.id}:${platform}`] : (S.asking[k.c.id] || k.c._flipping)) return toast("Still being written. Earlier versions open when it's done.");
  const list = platform ? ((k.c.drafts || {})[platform] || {}).history || [] : k.c.research_history || [];
  Object.assign(H, { kind: platform ? "draft" : "research", c: k.c, tab: k.tab, platform: platform || null, index: null, current: list.length - 1 });
  $("#versions").innerHTML = versionsHtml(list);
  $("#preview").hidden = true; $("#preview").innerHTML = "";
  $('[data-act="use-version"]').disabled = true;
  openSheet("#histSheet");
}
async function previewVersion(btn) {
  const i = +btn.dataset.i; H.index = i;
  $$("#versions button").forEach(b => b.setAttribute("aria-pressed", b === btn));
  const q = new URLSearchParams({ kind: H.kind, index: String(i), id: H.c.id });
  if (H.kind === "research") q.set("day", (H.c.meta && H.c.meta.day) || utcDay()); else q.set("platform", H.platform);
  const pv = $("#preview");
  try {
    const e = await api("/api/history?" + q);
    pv.className = "preview " + (H.kind === "research" ? "read" : "md-draft");
    pv.innerHTML = H.kind === "research" ? rich(e.text) : richDraft(e.text);
    pv.hidden = false;
    $('[data-act="use-version"]').disabled = i === H.current || historyBusy();
  } catch (err) { toast(`Couldn't open that version: ${err.message}`); }
}
async function useVersion() {
  if (H.index == null || needsNet()) return;
  if (historyBusy()) { closeSheets(); return toast("Still being written. Try again when it's done."); }
  const body = { kind: H.kind, id: H.c.id, index: H.index };
  if (H.kind === "research") body.day = (H.c.meta && H.c.meta.day) || utcDay(); else body.platform = H.platform;
  try { await api("/api/revert", body); }
  catch (e) { toast(`Couldn't use it: ${e.message}`); return; }
  closeSheets(); toast("Using that version");
  await refreshCard(H.tab, H.c.id);
  if (H.tab === "feed") scheduleRead(H.c.id);    // the newest version is now this one: read it again on screen
}

async function copyDraft(k) {
  const t = $(".draft", k.el); if (!t) return;
  // the draft as written (Markdown or plain text); if they edited the shown draft, what they see now
  const d = ((k.c.drafts || {})[S.savedSel[k.c.id]] || {});
  const text = t.dataset.edited ? t.innerText : (d.text || t.innerText);
  try { await navigator.clipboard.writeText(text); toast("Copied"); }
  catch {
    const r = document.createRange(); r.selectNodeContents(t); const s = getSelection(); s.removeAllRanges(); s.addRange(r);
    try { document.execCommand("copy"); toast("Copied"); } catch { toast("Select the text and copy it"); }
  }
}

// ---------------------------------------------------------------- voice: say what to change
// Tap the mic to record, tap again to stop. The laptop transcribes it; the text lands in the
// field to edit before sending. No MediaRecorder or no secure context: no mic.
const MIC = {
  ok: !!(window.isSecureContext && window.MediaRecorder && navigator.mediaDevices && navigator.mediaDevices.getUserMedia),
  rec: null, btn: null,
};
function hideMics() { MIC.ok = false; $$(".mic").forEach(b => b.remove()); }
async function mic(btn) {
  if (MIC.rec) { MIC.rec.stop(); return; }
  if (needsNet()) return;
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
  catch { hideMics(); toast("The microphone isn't available here; type it instead"); return; }
  const chunks = [];
  let rec;
  try { rec = new MediaRecorder(stream); } catch { stream.getTracks().forEach(t => t.stop()); hideMics(); return; }
  MIC.rec = rec; MIC.btn = btn;
  btn.classList.add("rec"); btn.setAttribute("aria-label", "Stop recording");
  rec.ondataavailable = e => { if (e.data && e.data.size) chunks.push(e.data); };
  rec.onstop = async () => {
    stream.getTracks().forEach(t => t.stop());
    MIC.rec = null;
    btn.classList.remove("rec"); btn.classList.add("busy"); btn.setAttribute("aria-label", "Say it instead");
    const type = (rec.mimeType || (chunks[0] && chunks[0].type) || "audio/webm").split(";")[0];
    const box = btn.closest("form, .stylefield"), input = box && $("input", box);
    try {
      const r = await fetch("/api/transcribe", { method: "POST", headers: { ...headers(false), "Content-Type": type }, body: new Blob(chunks, { type }) });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.error || r.status);
      const text = (data.text || "").trim();
      if (input && text) { input.value = input.value.trim() ? input.value.trim() + " " + text : text; input.dispatchEvent(new Event("input", { bubbles: true })); input.focus(); }
      else if (!text) toast("Didn't catch that; try again");
    } catch (e) { toast(`Couldn't transcribe: ${e.message}`); }
    finally { btn.classList.remove("busy"); }
  };
  rec.start();
}

// ---------------------------------------------------------------- profiles
function avatarHtml(p) {
  return `<span class="avatar" style="background:${esc(p.color || colorFor(p.slug))}">${esc((p.name || p.slug || "?").trim()[0].toUpperCase())}</span>`;
}
function showMe() {
  $$("[data-me]").forEach(a => {
    a.textContent = profile ? (profile.name || profile.slug)[0].toUpperCase() : "?";
    a.style.background = profile ? profile.color || colorFor(profile.slug) : "var(--faint)";
  });
  $$("[data-me-name]").forEach(n => n.textContent = profile ? profile.name || profile.slug : "Who's reading?");
}
let PEOPLE = [];
async function openProfiles(first) {
  const hint = $("#profileHint"); hint.hidden = true;
  try { PEOPLE = await api("/api/profiles"); if (!Array.isArray(PEOPLE)) PEOPLE = (PEOPLE && PEOPLE.profiles) || []; }
  catch { PEOPLE = []; if (!navigator.onLine) { hint.textContent = "Connect once to pick who's reading."; hint.hidden = false; } }
  $("#people").innerHTML = PEOPLE.map(p => `<button class="person" data-slug="${esc(p.slug)}" aria-pressed="${!!profile && profile.slug === p.slug}">${avatarHtml(p)}${esc(p.name || p.slug)}</button>`).join("");
  $("#people").hidden = !PEOPLE.length;
  $("#newName").value = "";
  $("#newName").placeholder = PEOPLE.length ? "Or add your name" : "Your name";
  syncProfileBtn();
  $("#profileSheet").dataset.first = first ? "1" : "";
  openSheet("#profileSheet");
}
function syncProfileBtn() {
  $('[data-act="profile-done"]').disabled = !($("#newName").value.trim() || $('.person[aria-pressed="true"]'));
}
async function profileDone() {
  const nm = $("#newName").value.trim();
  let chosen;
  if (nm) {
    try { const r = await api("/api/profiles", { name: nm }); chosen = { slug: r.slug, name: r.name || nm, color: r.color }; }
    catch (e) { const h = $("#profileHint"); h.textContent = `Couldn't add that name: ${e.message}`; h.hidden = false; return; }
  } else {
    const b = $('.person[aria-pressed="true"]'); if (!b) return;
    chosen = PEOPLE.find(p => p.slug === b.dataset.slug);
  }
  const changed = !profile || profile.slug !== chosen.slug;
  profile = { slug: chosen.slug, name: chosen.name, color: chosen.color };
  store.set("feed.profile", JSON.stringify(profile));
  showMe(); closeSheets(true);
  if (changed) { S.seenSent.clear(); S.savedSel = {}; loadAll(); }
}

// ---------------------------------------------------------------- the key (token)
// A home-screen app on iPhone gets its own storage, so the installed app's start_url carries
// the key (the server fills it into manifest.webmanifest?t=). With no key at all, ask for it.
function askKey() { if (!$("#keySheet").classList.contains("on")) { closeSheets(true); openSheet("#keySheet"); } }
function keyFrom(text) {
  const t = text.trim();
  try { const u = new URL(t); return u.searchParams.get("t") || ""; } catch {}
  const m = t.match(/[?&]t=([^&#\s]+)/);
  return m ? decodeURIComponent(m[1]) : /^[\w.~-]{8,}$/.test(t) ? t : "";
}
function keyDone() {
  const k = keyFrom($("#keyInput").value); if (!k) return;
  store.set("feed.token", k);
  location.replace(location.pathname + "?t=" + encodeURIComponent(k));
}
if (TOKEN) { try { $("#manifest").href = "manifest.webmanifest?t=" + encodeURIComponent(TOKEN); } catch {} }

// ---------------------------------------------------------------- tabs, chips, day
const TITLES = { feed: "Feed", saved: "Saved", follow: "Follow", about: "About you", status: "Status" };
function setTab(id) {
  S.tab = id;
  $$(".view").forEach(v => v.classList.toggle("on", v.id === id));
  $$("[data-tab]").forEach(b => b.dataset.tab === id ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  const arch = !!S.arch[id];
  $("#ttl").textContent = arch ? "Archived" : TITLES[id];
  $$(".feed-only").forEach(b => b.hidden = id !== "feed" || arch);
  const page = id === "status" || id === "about";
  $("#refresh").hidden = id === "saved" || page || arch;
  $('[data-act="followmore"]').hidden = S.arch.follow;
  const ab = $("#archBtn");
  ab.hidden = id === "saved" || page;
  ab.setAttribute("aria-pressed", String(arch));
  ab.setAttribute("aria-label", arch ? `Back to ${TITLES[id]}` : "Show archived");
  $("use", ab).setAttribute("href", arch ? "#i-unarchive" : "#i-archive");
  $("#refresh").setAttribute("aria-label", id === "follow" ? "Find more people" : "Refresh research");
  showRunning();
  window.scrollTo({ top: 0 });
  load(id);
}
function chips(tab) {
  const f = S.filters[tab];
  $(`[data-chips="${tab}"]`).innerHTML = `<button class="chip" data-chip="" aria-pressed="${!f.size}">All</button>`
    + CHIPS[tab].map(p => `<button class="chip" data-chip="${p}" aria-pressed="${f.has(p)}" aria-label="${esc(name(p))}" title="${esc(name(p))}">${brand(p)}</button>`).join("");
}
// ---------------------------------------------------------------- events
document.addEventListener("click", e => {
  const t = e.target;
  const dragged = t.closest && t.closest(".card.swipe");
  if (dragged && dragged._dragged) { e.preventDefault(); return; }
  if (t.closest("#scrim")) return closeSheets();
  const tab = t.closest("[data-tab]"); if (tab) return setTab(tab.dataset.tab);
  const chip = t.closest("[data-chip]");
  if (chip) {
    const tabId = chip.parentElement.dataset.chips, f = S.filters[tabId], p = chip.dataset.chip;
    f.clear(); if (p) f.add(p); // one platform at a time
    chips(tabId); return load(tabId);
  }
  const pick = t.closest(".pick");
  if (pick) {
    const group = pick.parentElement.dataset.picks;
    if (group === "fit") return setFit(pick.dataset.p);
    if (group === "dig") $$(".pick", pick.parentElement).forEach(b => b.setAttribute("aria-pressed", b === pick));
    else pick.setAttribute("aria-pressed", pick.getAttribute("aria-pressed") !== "true");
    return group === "dig" ? syncDigBtn() : syncSaveBtn();
  }
  const person = t.closest(".person");
  if (person) { $$(".person").forEach(b => b.setAttribute("aria-pressed", b === person)); $("#newName").value = ""; return syncProfileBtn(); }

  const a = t.closest("[data-act]"); if (!a) return;
  const act = a.dataset.act, k = cardOf(a);
  switch (act) {
    case "open":
      if (k) { if (k.tab === "feed") markSeen(k.c); if (a.tagName !== "A" && safeUrl(k.c.link)) window.open(safeUrl(k.c.link), "_blank", "noopener"); }
      return;
    case "flip": return k && flip(k);
    case "save": return k && openSave(k);
    case "save-done": return saveDone();
    case "dig": return k ? (needsNet() || openDig(k)) : null;
    case "search": return needsNet() || openDig(null);
    case "dig-done": return digDone();
    case "refresh":
      if (S.tab === "follow") return longJob("followmore");
      if (Object.values(S.jobs).some(x => x.kind === "refresh")) return openProgress();
      return needsNet() || askRun();      // a run takes hours: ask first
    case "run-done": closeSheets(); return longJob("refresh");
    case "run-continue": closeSheets(); return longJob("refresh", "continue");
    case "run-repair": closeSheets(); return longJob("refresh", "repair");
    case "process":
      closeSheets();
      api("/api/doc?name=research-process").then(d => { $("#docBody").innerHTML = rich(d.md); openSheet("#docSheet"); $("#docSheet").scrollTop = 0; })
        .catch(() => toast("Couldn't load it. Restart the feed on the laptop?"));
      return;
    case "close": return closeSheets();
    case "about-reset": return confirm("Go back to the starting text? What you wrote here is removed.") && saveAbout({ reset: true }, "Back to the starting text.");
    case "login": return login(a.dataset.p);
    case "followmore": return longJob("followmore");
    case "archive-view": return setArchived(!S.arch[S.tab]);
    case "fit-menu": return openFit();
    case "score": return k && openScore(k);
    case "archive": return k && throwAway(k.el, -1);
    case "unarchive": return k && throwAway(k.el, 1);
    case "stop": return stopJob();
    case "progress": return S.tab === "follow" ? null : openProgress();
    case "stop-run": return stopRun();
    case "profile": return openProfiles(false);
    case "profile-done": return profileDone();
    case "key-done": return keyDone();
    case "make": {
      const p = a.dataset.p;
      if ((k.c.drafts || {})[p] || S.writing[`${k.c.id}:${p}`]) { S.savedSel[k.c.id] = p; return rerenderCard("saved", k.c.id); }
      const style = (S.styles[k.c.id] || "").trim();
      return draftJob(k, "create", p, style ? { style } : {});
    }
    case "history": return k && openHistory(k, a.dataset.p);
    case "version": return previewVersion(a);
    case "use-version": return useVersion();
    case "copy": return copyDraft(k);
    case "mic": return mic(a);
    case "unsave":
      return mark({ collection: "saved", id: k.c.id, action: "unsave" }).then(ok => {
        if (!ok) return; S.cards.saved = S.cards.saved.filter(x => x.id !== k.c.id); render("saved"); toast("Removed from saved");
      });
  }
});
function tapToast() { const f = toastAct; if (!f) return; toastAct = null; nextToast(); f(); }
$("#toast").addEventListener("click", tapToast);
$("#toast").addEventListener("keydown", e => { if (toastAct && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); tapToast(); } });

document.addEventListener("submit", e => {
  const f = e.target.closest("form[data-act]"); if (!f) return;
  e.preventDefault();
  const k = cardOf(f), input = $("input", f), text = input.value.trim();
  if (!k || !text) return input.focus();
  if (f.dataset.act === "revise") draftJob(k, "revise", S.savedSel[k.c.id], { instruction: text });
  if (f.dataset.act === "ask") ask(k, text);
});
document.addEventListener("input", e => {
  if (e.target.id === "digQuery") syncDigBtn();
  if (e.target.classList && e.target.classList.contains("draft")) e.target.dataset.edited = "1";
  if (e.target.dataset && e.target.dataset.style) S.styles[e.target.dataset.style] = e.target.value;
  if (e.target.id === "keyInput") $('[data-act="key-done"]').disabled = !keyFrom(e.target.value);
  if (e.target.id === "newName") { if (e.target.value.trim()) $$(".person").forEach(b => b.setAttribute("aria-pressed", "false")); syncProfileBtn(); }
});
document.addEventListener("keydown", e => {
  if (e.key === "Escape") closeSheets();
  if (e.key === "Enter" && e.target.id === "newName" && !$('[data-act="profile-done"]').disabled) profileDone();
  if (e.key === "Enter" && e.target.id === "digQuery" && !$('[data-act="dig-done"]').disabled) digDone();
  if (e.key === "Enter" && e.target.id === "saveNote") saveDone();
  if (e.key === "Enter" && e.target.id === "keyInput" && keyFrom(e.target.value)) keyDone();
});

// ---------------------------------------------------------------- swiping (feed and follow)
function setArchived(on) {
  S.arch[S.tab] = on;
  setTab(S.tab);
}
// Drag a card sideways and let go past 30% of its width. On the Home feed, a left swipe turns the
// card to its research side (archiving there is the Archive button on each card). On Follow, either
// way throws it into the archive; in any archive, it brings the card back out. Vertical moves scroll
// as usual (touch-action: pan-y), so the browser cancels the drag itself when they scroll. A feed
// card on its research side flips back with a swipe either way (by touch only, so a mouse can still
// select its text).
let drag = null;
for (const list of ["#feedList", "#followList"]) $(list).addEventListener("pointerdown", e => {
  const el = e.target.closest(".card.swipe");
  if (!el || e.button > 0 || e.target.closest("button, input, form, textarea, [contenteditable]")) return;
  const flips = el.dataset.c === "feed" && !S.arch.feed;
  const back = el.classList.contains("flipped");
  if (back && (!flips || e.pointerType === "mouse")) return;
  drag = { el, flips, back, x: e.clientX, y: e.clientY, dx: 0, on: false, id: e.pointerId };
});
addEventListener("pointermove", e => {
  if (!drag || e.pointerId !== drag.id) return;
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
  if (!drag.on) {
    if (Math.abs(dx) < 10) return;
    if (Math.abs(dy) > Math.abs(dx)) { drag = null; return; }
    drag.on = true; drag.el.classList.add("dragging");
    try { drag.el.setPointerCapture(e.pointerId); } catch {}
  }
  drag.dx = dx;
  if (drag.raf) return;
  const d = drag;
  d.raf = requestAnimationFrame(() => {
    d.raf = 0; if (drag !== d) return;
    const w = d.w || (d.w = d.el.offsetWidth);
    if (d.flips) {   // a feed card only follows the finger a little; on the front only a left pull counts
      const x = d.back ? Math.max(-w * .45, Math.min(w * .45, d.dx * .6)) : Math.max(-w * .45, Math.min(w * .12, d.dx * .6));
      d.el.style.transform = `translateX(${x}px)`;
      d.el.classList.toggle("will-go", d.back ? Math.abs(d.dx) > w * .3 : d.dx < -w * .3);
      return;
    }
    d.el.style.transform = `translateX(${d.dx}px) rotate(${d.dx / 40}deg)`;
    d.el.style.opacity = String(Math.max(.4, 1 - Math.abs(d.dx) / (w * 1.3)));
    d.el.classList.toggle("will-go", Math.abs(d.dx) > w * .3);
  });
});
function endDrag(e) {
  if (!drag || e.pointerId !== drag.id) return;
  const { el, dx, on, raf, flips, back } = drag; drag = null;
  if (raf) cancelAnimationFrame(raf);
  if (!on) return;
  el._dragged = true; setTimeout(() => { el._dragged = false; }, 80);
  el.classList.remove("dragging", "will-go");
  if (flips) {
    el.style.transform = ""; el.style.opacity = "";
    const k = cardOf(el), far = el.offsetWidth * .3;
    if (e.type === "pointerup" && (back ? Math.abs(dx) > far : dx < -far) && k && k.c) flip(k);
    return;
  }
  if (e.type === "pointerup" && Math.abs(dx) > el.offsetWidth * .3) throwAway(el, dx > 0 ? 1 : -1);
  else { el.style.transform = ""; el.style.opacity = ""; }
}
addEventListener("pointerup", endDrag);
addEventListener("pointercancel", endDrag);
async function throwAway(el, dir) {
  const tab = el.dataset.c, id = el.dataset.id, putBack = !!S.arch[tab];
  const c = findCard(tab, id), day = tab === "feed" && c ? cardDay(c) : undefined;
  const body = act => ({ collection: tab, id, action: act, ...(day ? { day } : {}) });
  el.classList.add("thrown");
  el.style.transform = `translateX(${dir * 130}vw) rotate(${dir * 16}deg)`; el.style.opacity = "0";
  el.style.height = el.offsetHeight + "px";
  setTimeout(() => el.classList.add("gone"), 230);
  const ok = await mark(body(putBack ? "unarchive" : "archive"));
  if (!ok) { load(tab); return; }
  S.cards[tab] = S.cards[tab].filter(x => x.id !== id);
  setTimeout(() => {
    el.remove();
    // a date line with no cards left under it goes too
    $$(`${LIST[tab]} .daysep`).forEach(s => { const n = s.nextElementSibling; if (!n || n.classList.contains("daysep")) s.remove(); });
    if (!S.cards[tab].length && S.tab === tab) render(tab);
  }, 560);
  toast(putBack ? `Put back in ${TITLES[tab]}` : "Archived", "Tap to undo", async () => {
    if (await mark(body(putBack ? "archive" : "unarchive"))) load(tab);
  }, { key: `archive:${tab}:${id}` });
}

function netState() {
  document.body.classList.toggle("offline", !navigator.onLine);
  if (navigator.onLine) Q.replay();
}
addEventListener("online", () => { netState(); load(S.tab); restoreJobs(); });
addEventListener("offline", netState);

// ---------------------------------------------------------------- boot
async function collections() {
  let list;
  try { list = await api("/api/collections"); } catch { return; }
  for (const c of Array.isArray(list) ? list : []) {
    if (!TITLES[c.id]) continue;
    if (c.title) { TITLES[c.id] = c.title; $$(`[data-tab="${c.id}"]`).forEach(b => b.lastChild.nodeType === 3 ? (b.lastChild.textContent = c.title) : b.setAttribute("aria-label", c.title)); }
  }
  $("#ttl").textContent = S.arch[S.tab] ? "Archived" : TITLES[S.tab];
}
function loadAll() { load("feed"); if (S.tab !== "feed") load(S.tab); restoreJobs(); loadLastRun(); Q.replay(); }
loadStatus(); loadLastRun();
chips("saved"); chips("follow"); showMe(); netState(); paintFit(); setTab("feed"); collections();
if (!TOKEN) askKey(); else if (!profile) openProfiles(true); else restoreJobs();
if ("serviceWorker" in navigator) { try { navigator.serviceWorker.register("sw.js").catch(() => {}); } catch {} }
})();
