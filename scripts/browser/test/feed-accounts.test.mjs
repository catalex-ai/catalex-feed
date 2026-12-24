// The Status tab: one row per account, with its times and the right button.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const { accountsHtml, accountsNeedYou } = createRequire(import.meta.url)("../../../app/feed/util.js");
const acc = (platform, state, more = {}) => ({ platform, name: platform, state, off: false, ...more });
const page = (accounts, more = {}) => accountsHtml({ local: true, login: null, accounts, ...more });

test("a signed-in account shows its three times", () => {
  const h = page([acc("x", "signed_in", { last_login: "2026-12-01T10:00:00Z", last_used: "2026-12-03T10:00:00Z" })]);
  assert.match(h, /Signed in/);
  assert.match(h, /Last login<\/dt><dd>1 Dec/);
  assert.match(h, /Last fetched<\/dt><dd>Never/);
  assert.match(h, /Last used<\/dt><dd>3 Dec/);
});

test("on the Mac each account has a button; elsewhere it says where to go", () => {
  const list = [acc("x", "none"), acc("reddit", "signed_out")];
  assert.match(page(list), /data-act="login" data-p="x"[^>]*>Sign in</);
  assert.match(page(list), /data-act="login" data-p="reddit"[^>]*>Sign in again</);
  const away = page(list, { local: false });
  assert.doesNotMatch(away, /data-act="login"/);
  assert.match(away, /on the Mac/);
});

test("while a window is open, no second one can be started", () => {
  const h = page([acc("x", "none"), acc("reddit", "none")], { login: { platform: "x", status: "running" } });
  assert.match(h, /Finish signing in/);
  assert.equal((h.match(/data-act="login"[^>]*disabled/g) || []).length, 2);
});

test("a failed login shows its reason on that account, escaped", () => {
  const h = page([acc("x", "none")], { login: { platform: "x", status: "error", error: "<img src=x>" } });
  assert.match(h, /&lt;img src=x&gt;/);
  assert.doesNotMatch(h, /<img/);
});

test("the dot: something signed out, or nothing signed in at all", () => {
  const need = list => accountsNeedYou({ accounts: list });
  assert.equal(need([acc("x", "signed_in"), acc("reddit", "none")]), false);    // they chose not to use it
  assert.equal(need([acc("x", "signed_in"), acc("reddit", "signed_out")]), true);
  assert.equal(need([acc("x", "none")]), true);
  assert.equal(need([acc("x", "signed_in"), acc("linkedin", "signed_out", { off: true })]), false);
});

test("an old failure isn't shown once the account is signed in", () => {
  assert.doesNotMatch(page([acc("x", "signed_in")], { login: { platform: "x", status: "error", error: "closed" } }), /closed/);
});

test("signed in shows at once, while Chrome is still closing", () => {
  const login = { platform: "x", status: "running", started: Date.parse("2026-12-24T14:00:00Z") / 1000 };
  const h = at => page([acc("x", "signed_in", { last_checked: at })], { login });
  assert.match(h("2026-12-24T14:01:00Z"), /class="acct-state ok">Signed in</);
  assert.match(h("2026-12-24T14:01:00Z"), /Chrome is closing/);
  assert.match(h("2026-12-24T13:00:00Z"), /Signing in…/);      // an older check: this one isn't done yet
});

const lark = (state, more = {}) => page([acc("x", "signed_in")], { lark: { state, last_login: null, expires: null, last_fetched: null, found: null, error: null, ...more } });

test("Lark shows its login, when it ends, and the last read", () => {
  const h = lark("signed_in", { last_login: "2026-12-24T10:00:00Z", expires: "2026-12-31T10:00:00Z", last_fetched: "2026-12-25T10:00:00Z", found: 1 });
  assert.match(h, /Newsletters \(Lark\)/);
  assert.match(h, /Login ends<\/dt><dd>31 Dec/);
  assert.match(h, /Last read<\/dt><dd>25 Dec/);
  assert.match(h, /found 1 newsletter\./);
  assert.doesNotMatch(h, /data-p="lark"/);          // signing in happens in Terminal
});

test("Lark signed out says what to run; a failed read says why, escaped", () => {
  assert.match(lark("signed_out"), /lark-cli auth login/);
  assert.match(lark("none"), /[Oo]ptional/);
  assert.match(lark("signed_in", { error: "<img src=x>" }), /&lt;img src=x&gt;/);
  assert.doesNotMatch(page([acc("x", "signed_in")]), /Lark/);      // an older server
});

test("the dot: Lark signed out, but not when it was never set up", () => {
  const need = state => accountsNeedYou({ accounts: [acc("x", "signed_in")], lark: { state } });
  assert.deepEqual([need("signed_out"), need("none"), need("signed_in")], [true, false, false]);
});
