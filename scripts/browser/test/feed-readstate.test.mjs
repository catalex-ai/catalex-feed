// Read state for research and drafts: none -> ready (unread) -> read -> newer version unread again.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const U = require("../../../app/feed/util.js");

const mem = () => { const m = new Map(); return { getItem: k => m.has(k) ? m.get(k) : null, setItem: (k, v) => m.set(k, String(v)) }; };
const v1 = "2026-11-28T19:00:00+00:00", v2 = "2026-11-28T20:00:00+00:00";
const card = h => ({ id: "t1", back_md: h.length ? "text" : null, research_history: h.map(at => ({ at })) });

test("research: unread when a job finishes, read once opened, unread again after a newer version", () => {
  const book = U.readBook(mem()), k = U.readKey("robin", "t1");
  assert.equal(U.readState(U.researchVersion(card([])), null, book.get(k)), "none");      // never generated
  assert.equal(U.readState(U.researchVersion(card([v1])), null, book.get(k)), "none");    // written in a batch, not theirs
  book.ready(k, v1);
  assert.equal(U.readState(U.researchVersion(card([v1])), null, book.get(k)), "unread");
  book.read(k, v1);
  assert.equal(U.readState(U.researchVersion(card([v1])), null, book.get(k)), "read");
  assert.equal(U.readState(U.researchVersion(card([v1, v2])), null, book.get(k)), "unread"); // after an Ask
  book.read(k, v2);
  assert.equal(U.readState(U.researchVersion(card([v1, v2])), null, book.get(k)), "read");
});

test("the server's read time wins when it is newer; profiles and platforms are separate", () => {
  const book = U.readBook(mem());
  assert.equal(U.readState(v2, v2, book.get(U.readKey("robin", "t1"))), "read");
  assert.equal(U.readState(v2, v1, {}), "unread");
  book.read(U.readKey("robin", "t1", "x"), v1);
  assert.equal(U.readState(v1, null, book.get(U.readKey("sam", "t1", "x"))), "none");
  assert.equal(U.readState(v1, null, book.get(U.readKey("robin", "t1", "linkedin"))), "none");
  assert.equal(U.readState(v1, null, book.get(U.readKey("robin", "t1", "x"))), "read");
});

test("drafts use their newest history time; a broken localStorage never throws", () => {
  assert.equal(U.draftVersion({ text: "a", history: [{ at: v1 }, { at: v2 }] }), v2);
  assert.equal(U.draftVersion({ text: "" }), null);
  const bad = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("full"); } };
  const book = U.readBook(bad);
  book.ready("k", v1);
  assert.equal(U.readState(v1, null, book.get("k")), "unread");
});

test("a version newer than this device's last load counts as ready; the first load marks nothing", () => {
  assert.equal(U.readState(v2, null, {}, v1), "unread");
  assert.equal(U.readState(v1, null, {}, v2), "none");
  assert.equal(U.readState(v2, null, {}, null), "none");
  assert.equal(U.readState(v2, v2, {}, v1), "read");
});

test("read() skips the write when that version is already read", () => {
  let writes = 0; const m = mem(); const st = { getItem: m.getItem, setItem: (k, v) => { writes++; m.setItem(k, v); } };
  const book = U.readBook(st);
  assert.equal(book.read("k", v1), true);
  assert.equal(book.read("k", v1), false);
  assert.equal(writes, 1);
});

test("the local map drops entries older than 30 days and keeps only the newest 500", () => {
  const day = 864e5; let now = Date.parse("2026-11-28T12:00:00Z");
  const st = mem();
  const old = {}; old["a:old"] = { read: v1, at: now - 31 * day }; old["a:fresh"] = { read: v1, at: now - day }; old["a:noat"] = { read: v1 };
  st.setItem("feed.read", JSON.stringify(old));
  const book = U.readBook(st, "feed.read", { now: () => now });
  assert.deepEqual(Object.keys(JSON.parse(st.getItem("feed.read"))), ["a:fresh"]);   // pruned on load
  for (let i = 0; i < 520; i++) { now += 1000; book.ready(`a:t${i}`); }
  const kept = Object.keys(JSON.parse(st.getItem("feed.read")));
  assert.equal(kept.length, 500);
  assert.ok(!kept.includes("a:fresh") && !kept.includes("a:t0") && kept.includes("a:t519"));  // oldest first out
  assert.equal(book.size(), 500);
});
