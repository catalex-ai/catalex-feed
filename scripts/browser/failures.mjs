// The day's failure log (research/days/<day>/failures.jsonl), so a run can repair what failed. Same lines as
// scripts/research/failures.py. A capture that failed is logged; the same capture working later clears it.
import { appendFileSync, mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { dataRoot } from "./lock.mjs";

export function noteCapture({ cmd, platform, url, day, opts = {} }, code, why) {
  try {
    if (!["list", "item", "page"].includes(cmd) || !url || !/^\d{4}-\d{2}-\d{2}$/.test(day)) return;
    if (process.env.FEED_UNATTENDED && !process.env.FEED_SESSION) return;      // a dig from the phone, not the run
    const dir = join(dataRoot(), "research/days", day), file = join(dir, "failures.jsonl");
    const key = `capture|${cmd}|${platform}|${url}`, out = `signed-out|${platform}`;
    const add = line => { mkdirSync(dir, { recursive: true }); appendFileSync(file, JSON.stringify({ at: new Date().toISOString(), ...line }) + "\n"); };
    if (code === 0) {
      const open = new Map();
      let text = ""; try { text = readFileSync(file, "utf8"); } catch {}
      for (const l of text.split("\n")) { try { const d = JSON.parse(l); if (d.key) open.set(d.key, !d.fixed); } catch {} }
      for (const k of [key, out]) if (open.get(k)) add({ key: k, fixed: true });
    } else if (code === 2 && /is signed out/.test(why)) add({ key: out, why: String(why).slice(0, 300), platform });
    else if (code === 4 || code === 75) add({ key, why: String(why || "no reason given").replace(/\s+/g, " ").slice(0, 300), cmd, platform, url, opts });
  } catch (e) { process.stderr.write(`failure log: ${e.message}\n`); }        // never the reason a capture fails
}
