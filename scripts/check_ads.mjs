// Headless check for web/ads.js. Runs the real file in a stub DOM so the ad
// behaviour can be asserted without a browser. Usage: node scripts/check_ads.mjs
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(here, "..", "web", "ads.js"), "utf8");
const cfgSrc = fs.readFileSync(path.join(here, "..", "web", "config.js"), "utf8");

const results = [];
const ok = (name, cond, extra = "") => results.push({ name, pass: !!cond, extra });

function makeElement(tag) {
  const e = {
    tagName: tag, className: "", textContent: "", removed: false, onclick: null, _html: "", _stubs: {},
    set innerHTML(v) { this._html = v; },
    get innerHTML() { return this._html; },
    querySelector(sel) { return this._stubs[sel] || null; },
    remove() { this.removed = true; },
  };
  return e;
}

const created = [];
const doc = {
  body: { children: [], appendChild(e) { this.children.push(e); } },
  createElement(tag) {
    const e = makeElement(tag);
    if (tag === "div") e._stubs = { "#adprog": { textContent: "" }, "#adskip": { onclick: null } };
    created.push(e);
    return e;
  },
  addEventListener() {}, removeEventListener() {},
};

const store = new Map();
const localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
  clear: () => store.clear(),
};

let adState = { ad_free_until: null, rewarded_today: 0, rewarded_cap: 3, rewarded_to_unlock: 3, placements_enabled: true };
const completions = [];
const fetch = async (url, opts = {}) => {
  if (url.endsWith("/api/ads/state")) return { ok: true, json: async () => adState };
  if (url.endsWith("/api/ads/complete")) {
    completions.push(JSON.parse(opts.body));
    adState = { ...adState, rewarded_today: adState.rewarded_today + 1 };
    return { ok: true, json: async () => adState };
  }
  throw new Error("unexpected fetch: " + url);
};

// Timers are compressed so a 3-second simulated ad runs in ~30 ms.
const fast = (ms) => Math.max(1, Math.round(ms / 100));
const sandbox = {
  console, fetch, localStorage, document: doc, Promise, JSON, Date, Math, Object, Error, String, Number,
  setTimeout: (fn, ms) => setTimeout(fn, fast(ms)),
  setInterval: (fn, ms) => setInterval(fn, fast(ms)),
  clearTimeout, clearInterval,
  crypto: { randomUUID: () => "11111111-2222-3333-4444-555555555555" },
  AWAAZ_DEV_ADS: true,
  AWAAZ_ADMOB: { rewarded: "" },
};
sandbox.window = sandbox;
const ctx = vm.createContext(sandbox);
vm.runInContext(cfgSrc, ctx, { filename: "config.js" });
vm.runInContext(src, ctx, { filename: "ads.js" });

const Ads = sandbox.window.AwaazAds;
const reset = () => { created.length = 0; doc.body.children.length = 0; };

// 1. An active ad-free window resolves instantly and shows nothing at all.
adState = { ...adState, ad_free_until: new Date(Date.now() + 3600e3).toISOString(), placements_enabled: false };
await Ads.refresh();
reset();
let r = await Ads.showRewarded("retry");
ok("ad-free resolves with no ad", r.granted && r.via === "free", JSON.stringify(r));
ok("ad-free draws no overlay", doc.body.children.length === 0);
ok("ad-free disables placements", Ads.canShow("retry") === false);

// 2. A simulated rewarded view counts once and unlocks the placement.
adState = { ad_free_until: null, rewarded_today: 0, rewarded_cap: 3, rewarded_to_unlock: 3, placements_enabled: true };
await Ads.refresh();
reset();
const before = completions.length;
const p = Ads.showRewarded("rapid_fire");
await new Promise((r2) => setTimeout(r2, 10));       // let the overlay mount
const mask = doc.body.children[0];
ok("dev ad mounts a full-page surface", mask && mask.className === "admask");
ok("dev ad is labelled as an advertisement", /Advertisement/.test(mask.innerHTML));
const prog = mask.querySelector("#adprog");
await new Promise((r2) => setTimeout(r2, 120));      // let the counter finish
r = await p;
ok("dev ad grants the placement", r.granted && r.via === "dev", JSON.stringify(r));
ok("dev ad posts exactly one completion", completions.length === before + 1);
ok("completion carries the placement", completions.at(-1).placement === "rapid_fire");
ok("overlay is removed afterwards", mask.removed === true);

// 3. Cancelling rejects and grants nothing.
await Ads.refresh();
reset();
const p2 = Ads.showRewarded("extra_story");
await new Promise((r2) => setTimeout(r2, 10));
doc.body.children[0].querySelector("#adskip").onclick();
let cancelled = false;
try { await p2; } catch { cancelled = true; }
ok("cancelling rejects", cancelled === true);
ok("cancelling grants nothing", Ads.canShow("extra_story") === true);

// 4. No native SDK and no dev mode: the feature is given away rather than blocked.
sandbox.AWAAZ_DEV_ADS = false;
await Ads.refresh();
reset();
r = await Ads.showRewarded("retry");
ok("missing ad never blocks the reader", r.granted === true && r.via === "unavailable", JSON.stringify(r));
ok("missing ad draws no overlay", doc.body.children.length === 0);

// 5. Unknown placements are refused outright.
let threw = false;
try { await Ads.showRewarded("banner"); } catch { threw = true; }
ok("unknown placement throws", threw === true);

const failed = results.filter((x) => !x.pass);
for (const x of results) console.log(`${x.pass ? "PASS" : "FAIL"}  ${x.name}${x.extra && !x.pass ? "  " + x.extra : ""}`);
console.log(`\n${results.length - failed.length}/${results.length} checks passed`);
process.exit(failed.length ? 1 : 0);
