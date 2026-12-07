# Awaaz — Build Spec v2

## Ad-supported Android release on Google Play

**Hand this file to the coding agent. Work through the work packages in order. Do not skip WP1.**

---

## 0. How to use this document

Each work package (WP) has four parts: **Goal**, **Files**, **Steps**, **Acceptance**. Do not start a WP until the previous one's acceptance criteria pass. After every WP run `python -m pytest -q` — all tests must pass before you report the WP as done.

If something in this spec conflicts with the existing code, the existing code wins on *behaviour* and this spec wins on *requirements*. Ask one short question rather than guessing.

**Read §11 before you start.** You will be blocked on accounts, credentials and signing keys that you cannot create yourself. That is expected. §11 tells you exactly how to proceed, what to ask for, and what to do in the meantime so you are never idle. The one thing you must never do is invent a placeholder credential and keep going.

**What this spec can and cannot produce.** With the code work alone you can reach a build that installs on a physical Android device, runs the full daily loop, and shows rewarded ads against Google's test unit IDs. You cannot reach a store-submittable release, because that requires a real AdMob account, a signing keystore, a domain, a Play Console listing and a closed-testing window — all owned by the human. Do not claim otherwise in your reports.

---

## 1. What is changing and why

Awaaz today is a single-user personal PWA: one shared `APP_TOKEN`, one SQLite file, a Python server that must be running on the author's PC. It works. It cannot serve strangers.

The target is a **free, ad-supported Android app on Google Play**, monetised **only** through AdMob. There is no payment option and none may be built. Every design decision below is downstream of one arithmetic constraint:

> **Cost per daily active user must stay below ad revenue per daily active user.**

At current design that is roughly ₹33 cost against ₹17 revenue — a loss. The work packages below take cost to roughly ₹5 while keeping revenue near ₹8–12. The two biggest levers are **precomputing hints** (removes the most frequent LLM call entirely) and **removing forced full-screen ads** (protects retention, which is the only inventory an ad-funded app has).

The product's aesthetic is non-negotiable: white paper, black ink, serif, no colour, no animation. **A coloured banner ad inside a dossier would destroy the product.** This is why the ad plan uses opt-in rewarded video (full-screen, expected, user-chosen) and later native ads styled to match the page — never banners in content.

---

## 2. Hard rules — do not violate these

1. **No forced full-screen ads.** No AdMob interstitial. No app-open ad. The only full-screen ads permitted are **rewarded**, and only after an explicit user tap.
2. **No payment, purchase, subscription, or in-app-billing code of any kind.** The only monetisation is AdMob. Do not add a "premium" tier, price, or paywall.
3. **Never place an ad between reading and thinking, during recording, or on the result reveal.** Those three moments are the product.
4. **The UI stays e-ink.** White `#fff`, ink `#000`, secondary `#555`, 1px black borders, serif, no colour, no shadows, no rounded corners, no animation, no icons, no emoji.
5. **Never call an LLM from the browser.** Keys stay server-side.
6. **`GET /api/stories/{id}` must never return `hidden` or `recall_questions`.** This is already true; do not regress it.
7. **Every network call fails gracefully.** A dead RSS feed or a 429 must never crash a request or lose a user's recording.
8. **Keep the frontend framework-free.** Plain HTML/CSS/JS in `web/`. No React, Vue, Tailwind, npm build step, or TypeScript. Capacitor is the only addition and it must not introduce a bundler.
9. **All new settings go in `.env` → `server/config.py`.** Never hard-code model ids, ad unit ids, or secrets.

---

## 3. Current state (read this before changing anything)

```
server/
  config.py       all settings from .env
  db.py           SQLite schema + conn/rows/row/run helpers + today()/add_days()/j()/unj()
  groq_client.py  chat_json(), transcribe(); httpx, retries, 429 handling
  news.py         RSS feeds, headline fetch, trafilatura extraction
  prompts.py      all LLM prompts
  pipeline.py     build_today(), start_background(); STATE dict for progress
  metrics.py      compute_metrics(turns) -> fluency; pure functions, no LLM
  main.py         all /api routes
web/
  index.html  app.css  app.js (hash router, 373 lines)  sw.js  manifest.webmanifest  icons
```

Tables today: `stories, think_attempts, sessions, turns, predictions, recalls`.

Auth today: `auth(x_token: str = Header(default=""))` compares `X-Token` to `config.APP_TOKEN`.

Per-user LLM calls per session today: **hints (0–20)** + `think` (1) + `followup` (0–2) + `finish` (1, already batched — leave it alone).

Known defects this spec must fix:

- `stories.read_at`, `stories.think_score`, `stories.speak_score` are **global**, so users overwrite each other's progress.
- `hint()` calls the LLM on every request with no caching.
- The daily build runs lazily on first open, so user #1 pays and user #500 triggers a second build.
- Login screen + shared token blocks strangers and kills conversion.

---

## 4. Work packages

### WP1 — Multi-tenant foundation

**Goal.** Every user has isolated progress without a login screen.

**Files.** `server/db.py`, `server/main.py`, `web/app.js`

**Steps.**

1. Add `users` and `story_progress` tables (exact SQL in §5).
2. On first launch the client generates `crypto.randomUUID()` and stores it in `localStorage` as `awaaz_device`. Send it on every request as header `X-Device`.
3. Replace the `auth` dependency with `current_user(x_device: str = Header(default=""))`: if the id is absent or unknown, create the row and continue. No 401 for missing device — a new user is a valid user.
4. Keep `X-Token` **only** for `POST /api/ingest` (admin rebuild). Rename the env var to `ADMIN_TOKEN`; fall back to `APP_TOKEN` if unset so existing `.env` files keep working.
5. Move per-user fields off `stories` into `story_progress(user_id, story_id, read_at, think_score, speak_score)`. Rewrite the reads in `today()`, `mark_read()`, `think()`, `finish()`, `progress()` to join on `story_progress`.
6. Add `user_id` to `think_attempts`, `sessions`, `predictions`, `recalls`; scope every SELECT and UPDATE by it.
7. In `web/app.js`: delete the `#/login` route and its screen. On boot, ensure a device id exists, attach `X-Device` to the fetch wrapper, and drop `X-Token`. Keep a "Reset device" button in `#/settings` that clears `localStorage` and reloads.
8. Migrate existing data: `UPDATE ... SET user_id='legacy' WHERE user_id IS NULL`.

**Acceptance.**

- Two browsers with different `localStorage` see independent streaks, think scores and session history.
- No login screen appears on first launch; the app opens directly on Today.
- `POST /api/ingest` without `X-Token` returns 401; with it, builds.
- `pytest -q` passes.

---

### WP2 — Global daily dossier job

**Goal.** The three dossiers are built **once per day for all users**, not once per user.

**Files.** `server/pipeline.py`, `server/main.py`, new `scripts/daily_build.sh`

**Steps.**

1. Keep `build_today()` exactly as it is — it already only creates missing slots.
2. In `GET /api/today`, **stop triggering `start_background()`**. Instead return `building` from `STATE` only. If today has zero stories, return `{building: false, error: "Today's stories are not ready yet."}` and let the client show a quiet message plus a retry button.
3. Add `POST /api/admin/build` (requires `X-Token`) that calls `start_background(auto=False)` for manual recovery.
4. Add `scripts/daily_build.sh` containing `cd "$(dirname "$0")/.." && .venv/bin/python -m server.pipeline` and document the cron line in §11.
5. Precompute hints at the end of each dossier build — see WP3, which hooks into `build_today()`.

**Acceptance.**

- With cron disabled and no stories for today, opening the app shows the "not ready" state and does **not** start a build.
- `POST /api/admin/build` with `X-Token` starts a build; without it, 401.
- Building once populates 3 stories; a second run for the same day makes zero LLM calls (verify via `usage_daily` in WP8).

---

### WP3 — Precompute the hint ladder (biggest cost win)

**Goal.** A hint request becomes a database read. Zero LLM calls.

**Files.** `server/prompts.py`, `server/pipeline.py`, `server/main.py`, `server/db.py`

**Steps.**

1. Add table `story_hints(story_id, field, level, hint)` with `PRIMARY KEY(story_id, field, level)`.
2. Add `prompts.HINTS_BATCH_SYSTEM` that takes one story plus its full hidden reference analysis and returns JSON of the form:  
   `{"affected": {"1": "...", "2": "...", "3": "..."}, "stakeholders": {...}, "worries": {...}, "upsides": {...}, "prediction": {...}}`  
   Levels 1–3 only. Level 1 = a lens ("Think about physical infrastructure."), level 2 = a category with one example, level 3 = one missing item so the user finds the rest. **Level 4 is not generated** — it is the raw reference list, already stored.
3. Generate all 15 hints per story in **two batched calls** (split fields 3+2 to stay inside the token budget). Do this inside `build_today()` immediately after the dossier row is inserted. On failure, log and continue — the story is still usable.
4. Rewrite `hint()`: for `level == 4` return the reference list as today; for levels 1–3, `SELECT hint FROM story_hints WHERE story_id=? AND field=? AND level=?`. If the row is missing, fall back to the current LLM path so nothing breaks.
5. Keep the response shape identical (`{"level": n, "hint": "..."}`) so `web/app.js` needs no change.

**Acceptance.**

- After a build, `SELECT COUNT(*) FROM story_hints` returns 15 per story.
- Requesting all four levels for all five fields makes **zero** LLM calls (assert via `usage_daily`).
- Hint text is distinct per level and never leaks the level-4 reveal at level 1.

---


### WP4 — Cheaper thinking score

**Goal.** Cut the cost of `think` without changing the rubric or the score distribution.

**Files.** `server/config.py`, `server/groq_client.py`, `server/main.py`

**Steps.**

1. Add `LLM_MODEL_CHEAP` to config (default `openai/gpt-oss-20b`).
2. Give `chat_json()` an optional `model=` argument. Route `think`, `followup` and `finish` to `LLM_MODEL_CHEAP`. **Keep the dossier and hint-batch generation on `LLM_MODEL`** (the large model) — quality there is amortised across all users, so it is nearly free per user.
3. Add a coverage pre-pass in `think()` before the LLM call: embed the reader's answer and each string in `hidden.affected_areas` / `worries` / `upsides`, and compute mean best-match cosine similarity. Pass the result into the prompt as `COVERAGE_ESTIMATE: 0.62` and instruct the model to use it only to calibrate `breadth`, never to score other dimensions. Put the embedding call behind a config flag `USE_EMBEDDINGS` (default on) with a graceful skip on failure.
4. Do **not** change the scoring formula. `breadth + depth + balance + evidence − min(20, 2 × hints_used)` stays exactly as it is.

**Acceptance.**

- `think` works with `USE_EMBEDDINGS=0` and `=1`.
- Average answers still land 50–65 (run 5 sample answers through both paths and compare).
- A `think` call records into `usage_daily` against the cheap provider.

---

### WP5 — Ad system (rewarded only in v1)

**Goal.** Ad revenue without a single forced ad.

**Files.** new `web/ads.js`, `web/app.js`, `web/app.css`, `server/main.py`, `server/db.py`

**Steps.**

1. Add tables `ad_events` and `users.ad_free_until` (SQL in §5).
2. **Placements — exactly these three, nothing else:**
   - `retry` — before starting a retry session. User already has their score, so this is an extra attempt, not a toll on the main result.
   - `extra_story` — to unlock a 4th story after today's three.
   - `rapid_fire` — to unlock a 30-second rapid-fire round.
3. **Ad-free bank.** `users.rewarded_today` + `users.rewarded_day` count completed rewarded views for the current day. On the 3rd completion set `ad_free_until = now + AD_FREE_HOURS` and suppress all three placements until it expires. Reset the counter when `rewarded_day != today`.
4. **Server-side verification.** Create `GET /api/ads/ssv` implementing AdMob's rewarded SSV callback: verify the signature against the AdMob public keys, then write `ad_events(completed=1)` and bump the counter. **Never trust a client-reported completion.** If SSV is not yet configured, gate with a `DEV_ADS=1` flag that simulates completion locally — and make sure `DEV_ADS` is off in the shipped build.
5. `web/ads.js` exposes `showRewarded(placement)` returning a Promise. In the browser it resolves immediately when `ad_free_until` is in the future. In the Capacitor build it calls the AdMob plugin.
6. Add `GET /api/ads/state` → `{ad_free_until, rewarded_today, rewarded_cap, placements_enabled}` and render a small honest line in Settings: "Ads keep Awaaz free. Watch 3 to go ad-free for 24 hours."
7. **Do not** add a banner, interstitial, app-open ad, or native ad in v1. Those are WP9.

**Acceptance.**

- Tapping Retry with an active ad-free window starts the session immediately, no ad.
- Three verified completions set `ad_free_until` and all three placements disappear until expiry.
- A forged client-side "completed" call does not increment the counter when `DEV_ADS=0`.
- No ad appears between reading and thinking, during recording, or on the result screen.

---

### WP6 — "Would pay" email capture

**Goal.** Capture willingness to pay without any payment infrastructure.

**Files.** `server/main.py`, `server/db.py`, `web/app.js`

**Steps.**

1. Add table `pay_interest(email, note, created_at)` with a unique index on `email`.
2. Add `POST /api/pay-interest` accepting `{email, note?}`. Validate loosely (contains `@`, length 5–120). Return `{ok: true}` whether or not the row already existed — never leak whether an email is on the list.
3. On the ad-free bank screen add one line and one input: "Prefer to just pay? Leave your email and I'll tell you when that exists." Submit, then replace the input with a plain confirmation.
4. **No payment code, no pricing, no checkout.** This is a mailing list, nothing more.

**Acceptance.**

- Submitting a valid email inserts one row; submitting it twice inserts none and still returns `{ok: true}`.
- Invalid input returns 422 with a readable message.
- No payment, IAP, or pricing string exists anywhere in the repo.

---

### WP7 — Capacitor shell for Google Play

**Goal.** A real Android app that can host the AdMob native SDK.

**Files.** new `capacitor.config.json`, `android/`, `package.json`, `web/index.html`

**Steps.**

1. `npm init -y`, then install `@capacitor/core @capacitor/cli @capacitor/android @capacitor-community/admob`. Run `npx cap init Awaaz com.<yourdomain>.awaaz --web-dir=web`, then `npx cap add android`.
2. Set `android/app/build.gradle`: `compileSdk 36`, `targetSdk 36` (**required** for new apps on Play since 31 Aug 2026), `minSdk 24`.
3. Add the AdMob app id to `android/app/src/main/AndroidManifest.xml` as `com.google.android.gms.ads.APPLICATION_ID`.
4. Request `RECORD_AUDIO` at runtime through the Capacitor plugin, not on page load. The existing `getUserMedia` flow stays; only the permission prompt moves native.
5. Add an app icon at all densities generated from `scripts/make_icons.py` output.
6. `web/sw.js`: keep network-first, but skip the service worker entirely inside Capacitor (`if (window.Capacitor) return;`) — a service worker in a WebView serves stale shells and causes white screens.
7. **Minimum-functionality defence.** Play rejects thin website wrappers. The app already ships native AdMob, native mic capture, native permission handling and offline caching of today's dossiers — document all four in the store listing and the production-access questionnaire.

**Acceptance.**

- `npx cap sync android && ./gradlew assembleDebug` produces an installable APK.
- The app opens, builds no stories of its own, loads today's dossiers from the server, records audio and returns a score.
- Airplane mode with today's dossiers already cached still renders the story text (read-only).
- The service worker is absent from the WebView network log.

---

### WP8 — Cost guardrails and provider routing

**Goal.** Free tiers carry the app to the point where revenue covers paid inference. No key rotation.

**Files.** new `server/llm_router.py`, `server/groq_client.py`, `server/config.py`, `server/main.py`

**Steps.**

1. Add table `usage_daily(day, provider, calls, tokens_in, tokens_out)`.
2. Create `server/llm_router.py` with an ordered provider list from config, e.g. `LLM_PROVIDERS=groq,cloudflare,gemini`. Each provider gets an adapter exposing `chat_json()` and `transcribe()`. **One credential per provider, read from `.env`.**
3. On 429 or 5xx, advance to the next provider and retry the same request once. On total exhaustion raise a typed `AllProvidersDown` and let `main.py` return the existing friendly error — the UI already handles this.
4. Record every call into `usage_daily`, including a `tokens_in/out` estimate when the provider returns usage.
5. Add `GET /api/admin/usage` (requires `X-Token`) returning today's per-provider totals plus `% of configured daily budget`. Log a warning at 70%.
6. Add config: `DAILY_CALL_BUDGET` (default 2000) and `DAILY_TOKEN_BUDGET` (default 400000). When either is exceeded, degrade gracefully: `think` and `finish` still run (cheap model), but `followup` generation returns the existing static fallback string and hint requests fall through to the level-4 reveal.
7. **Explicitly forbidden:** generating or accepting multiple keys for the same provider, cycling keys, or any code that treats "quota exhausted" as "try another key". If the router sees more than one key per provider in config it must raise at startup.

**Acceptance.**

- Forcing a 429 on the primary provider routes to the secondary and returns a valid result.
- `usage_daily` increments for every LLM and ASR call.
- Exceeding `DAILY_CALL_BUDGET` does not produce a 500; the app degrades to the documented behaviour.
- Configuring two keys for one provider fails fast at startup with a clear message.

---

### WP9 — v1.1 only: native ads in the dossier

**Do not build this before WP1–WP8 ship.** It exists for revenue, not for launch.

**Goal.** Non-blocking ad inventory that matches the e-ink page.

**Steps.**

1. Write a thin custom Capacitor plugin wrapping AdMob's `NativeAdView`. Expose `showNativeAd({adUnitId, slotId, x, y, w, h})` and `hideNativeAd({slotId})`.
2. Render the ad as a bordered block in the dossier flow: 1px black border, serif, black on white, a small uppercase "AD" label, max 2 per dossier, placed between sections — never inside `what_happened`.
3. **A banner ad is forbidden inside content.** It renders in colour and would break the design. If the native plugin proves infeasible, ship without in-content ads rather than with banners.

**Acceptance.**

- The ad block is visually indistinguishable in typography from a classified in the page.
- Two maximum per dossier, never adjacent.
- Removing the plugin leaves the app fully functional.

---


## 5. Database migration (exact SQL)

Append to `SCHEMA` in `server/db.py`. All statements must be idempotent.

```sql
CREATE TABLE IF NOT EXISTS users(
  id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  tz TEXT DEFAULT 'Asia/Kolkata',
  ad_free_until TEXT,
  rewarded_today INTEGER NOT NULL DEFAULT 0,
  rewarded_day TEXT,
  streak_days INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS story_progress(
  user_id TEXT NOT NULL,
  story_id INTEGER NOT NULL,
  read_at TEXT,
  think_score INTEGER,
  speak_score INTEGER,
  PRIMARY KEY(user_id, story_id)
);

CREATE TABLE IF NOT EXISTS story_hints(
  story_id INTEGER NOT NULL,
  field TEXT NOT NULL,
  level INTEGER NOT NULL,
  hint TEXT NOT NULL,
  PRIMARY KEY(story_id, field, level)
);

CREATE TABLE IF NOT EXISTS ad_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id TEXT NOT NULL,
  placement TEXT NOT NULL,
  format TEXT NOT NULL,
  completed INTEGER NOT NULL,
  day TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pay_interest(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT NOT NULL,
  note TEXT DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_pay_interest_email ON pay_interest(email);

CREATE TABLE IF NOT EXISTS usage_daily(
  day TEXT NOT NULL,
  provider TEXT NOT NULL,
  calls INTEGER NOT NULL DEFAULT 0,
  tokens_in INTEGER NOT NULL DEFAULT 0,
  tokens_out INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(day, provider)
);
```

Column additions, guarded by a `PRAGMA table_info` check so re-running is safe:

```sql
ALTER TABLE think_attempts ADD COLUMN user_id TEXT;
ALTER TABLE sessions      ADD COLUMN user_id TEXT;
ALTER TABLE predictions   ADD COLUMN user_id TEXT;
ALTER TABLE recalls       ADD COLUMN user_id TEXT;
```

Backfill once: `UPDATE think_attempts SET user_id='legacy' WHERE user_id IS NULL;` (repeat for each table). Do **not** drop `stories.read_at` / `think_score` / `speak_score` — leave the columns in place, stop reading them, and copy any existing values into `story_progress` for `user_id='legacy'`.

---

## 6. API contract changes

| Method & path | Change |
|---|---|
| `GET /api/health` | unchanged, no auth |
| `POST /api/ingest` | now requires `X-Token` (admin) |
| `POST /api/admin/build` | **new**, requires `X-Token` |
| `GET /api/admin/usage` | **new**, requires `X-Token` |
| `GET /api/today` | no longer starts a build; adds `ad_state` |
| `GET /api/stories/{id}` | unchanged shape; still never returns `hidden` |
| `POST /api/stories/{id}/hint` | reads `story_hints`; response shape unchanged |
| `POST /api/stories/{id}/think` | routes to `LLM_MODEL_CHEAP`; adds optional coverage pre-pass |
| `POST /api/sessions/{sid}/turns` | unchanged in v1; may later accept `client_metrics` |
| `POST /api/sessions/{sid}/finish` | **do not change** — already one batched judge call |
| `GET /api/ads/state` | **new** |
| `GET /api/ads/ssv` | **new**, AdMob server-side verification callback |
| `POST /api/pay-interest` | **new** |

Header change: `X-Device: <uuid>` replaces `X-Token` for all user routes. `X-Token` survives only on admin routes.

---

## 7. Config additions (`server/config.py` + `.env.example`)

```ini
ADMIN_TOKEN=                      # falls back to APP_TOKEN if empty
LLM_MODEL=openai/gpt-oss-120b     # dossier + hint batch only
LLM_MODEL_CHEAP=openai/gpt-oss-20b
LLM_PROVIDERS=groq                # comma list: groq,cloudflare,gemini
USE_EMBEDDINGS=1
EMBED_MODEL=                      # leave empty to disable
DAILY_CALL_BUDGET=2000
DAILY_TOKEN_BUDGET=400000
ADMOB_APP_ID=
ADMOB_REWARDED_UNIT_ID=
ADMOB_NATIVE_UNIT_ID=
AD_FREE_HOURS=24
REWARDED_TO_UNLOCK=3
DAILY_REWARDED_CAP=3
DEV_ADS=0                         # must be 0 in any shipped build
```

---

## 8. Ad placement specification (the contract)

| Moment | Format | Blocking | Permitted |
|---|---|---|---|
| First open of the day | — | — | **No ad** |
| Reading the dossier | — | — | No ad in v1; native in v1.1 only |
| Thinking → result | — | — | **No ad, ever** |
| Recording / follow-up | — | — | **No ad, ever** |
| Speaking score reveal | — | — | **No ad, ever** |
| Tapping Retry | Rewarded, opt-in | Yes, chosen | Yes |
| Unlocking a 4th story | Rewarded, opt-in | Yes, chosen | Yes |
| Unlocking rapid-fire round | Rewarded, opt-in | Yes, chosen | Yes |

Hard caps: **3 rewarded per day per user**, then 24 hours ad-free automatically.

Rationale the coder should preserve: the reader's score is the thing they worked for. Never charge for it. Charge for *more practice*, which is additive and feels like a bonus rather than a toll.

---

## 9. Deployment

1. Target: **Oracle Cloud Always Free** (Ampere A1, 4 OCPU / 24 GB) or any small VPS. The server must not depend on the author's PC being awake.
2. `systemd` unit running `uvicorn server.main:app --host 127.0.0.1 --port 8000`, behind Caddy or nginx for TLS.
3. Cron: `30 5 * * * /opt/awaaz/scripts/daily_build.sh >> /var/log/awaaz-build.log 2>&1` (05:30 IST).
4. `app-ads.txt` served at the domain root, containing the AdMob publisher line, and the same domain entered in the Play listing. Without it you lose ad demand.
5. Back up `data/awaaz.db` daily with `sqlite3 .backup`; keep 7 days.

---

## 10. Definition of done

- [ ] `pytest -q` passes, including new tests for: hint precompute, device auth isolation, ad-free window, SSV rejection, usage accounting.
- [ ] Two devices with different `localStorage` never see each other's progress.
- [ ] A full day's loop works: read → think (4 hint levels) → speak (3 turns) → score → retry → recall.
- [ ] All four hint levels for all five fields are served with **zero** LLM calls after the daily build.
- [ ] Three rewarded completions grant 24 hours with no ad prompts anywhere.
- [ ] No forced full-screen ad exists in the build (grep the Android manifest and `ads.js`).
- [ ] No payment, IAP, price, or paywall string exists in the repo.
- [ ] A signed AAB installs on a physical device, targets API 36, and survives a cold start with the server unreachable (cached dossier renders).
- [ ] `GET /api/admin/usage` reports calls and budget percentage for today.
- [ ] Every screen is still black-on-white with no colour, shadow, radius or animation.

---

## 11. Blockers, provisioning and the ask protocol

### 11.1 The rule

Most of what will block you is **not code**. It is an account, a credential, a signing key, a domain, or a physical device. That is expected and it is not a failure on your part.

When you are blocked on something only the human can produce:

1. **Stop only the affected step.** Do not abandon the work package or the build.
2. **Continue every step and work package that is not blocked.** There is nearly always unblocked work; do it first.
3. **Use the documented sandbox fallback** in §11.3 so the code path stays buildable and testable.
4. **Post one `NEEDED` block** in the exact format of §11.2, then keep working on something else.

Never do any of the following:

- Invent an AdMob unit id, application id, package name, domain, or API key.
- Hard-code a fake credential, or commit any real credential to the repository.
- Ship or hand over a build with `DEV_ADS=1` or with Google's test ad ids still active.
- Silently skip an acceptance criterion and report the WP as done.

If a single missing value blocks an entire WP, say so plainly and move to the next WP in §13. Never sit idle waiting.

### 11.2 The exact format to ask in

Use this block verbatim, one per missing item, and put all of them in one message at the end of your turn:

```
NEEDED ─────────────────────────────────────────────
Item:        AdMob Android Application ID
Blocks:      WP7 step 3 (app will not start without it)
Why:         must be present in AndroidManifest.xml before the APK launches
How to get:  1. Sign in at admob.google.com
             2. Apps → Add app → Android
             3. If the app is not on Play yet, choose "No" when asked
             4. Copy the App ID (format: ca-app-pub-XXXXXXXXXXXXXXXX~XXXXXXXXXX)
Where it goes: .env  →  ADMOB_APP_ID=...
Meanwhile:   I am using Google's test app id (see §11.4) and continuing with WP7
             steps 4-7, which do not depend on it.
─────────────────────────────────────────────────────
```

Keep each block to those seven fields. No essays.

### 11.3 Everything you will need, and how the human gets it

**1. Groq API key — `GROQ_API_KEY`**
- **Blocks:** WP3, WP4, WP8, and every LLM and transcription call. Nothing runs without it.
- **How to get:** sign in at `console.groq.com` → API Keys → Create API Key → copy once (it is not shown again).
- **Where it goes:** `.env` as `GROQ_API_KEY=gsk_...`
- **Sandbox fallback:** none. This is the one genuinely hard requirement.
- **Note:** free tier is sufficient for development. **One key only** — §2 rule 4 and WP8 forbid a second.

**2. AdMob account — the container for everything ad-related**
- **Blocks:** WP5 against real ads, and all of WP9.
- **How to get:** `admob.google.com` → sign up with the same Google account as Play Console. It will ask you to link an **AdSense** account for payouts; that is mandatory and separate.
- **Where it goes:** nowhere in code. It produces the ids in items 3–5.
- **Sandbox fallback:** `DEV_ADS=1` in `.env` simulates a completed rewarded view locally so WP5 can be built and tested with no account at all.
- **Warning to relay to the human:** payout does not begin below **$100**, and the address PIN arrives by post (2–4 weeks in India). Start this on day one.

**3. AdMob Android Application ID — `ADMOB_APP_ID`**
- **Blocks:** WP7 step 3. The app crashes on launch without it.
- **How to get:** AdMob → Apps → Add app → Android → name it `Awaaz` → copy the App ID.
- **Where it goes:** `.env` as `ADMOB_APP_ID=`, and `AndroidManifest.xml` as the `com.google.android.gms.ads.APPLICATION_ID` meta-data value.
- **Sandbox fallback:** Google's test app id in §11.4.

**4. AdMob Rewarded ad unit ID — `ADMOB_REWARDED_UNIT_ID`**
- **Blocks:** WP5 real ads only.
- **How to get:** AdMob → your app → Ad units → Create ad unit → **Rewarded** → name it `awaaz_rewarded` → copy the unit id.
- **Where it goes:** `.env`.
- **Sandbox fallback:** Google's test rewarded id in §11.4.

**5. AdMob Native ad unit ID — `ADMOB_NATIVE_UNIT_ID`** *(v1.1 only, WP9)*
- **How to get:** AdMob → Ad units → Create ad unit → **Native**.
- **Sandbox fallback:** Google's test native id in §11.4. WP9 is out of scope for launch anyway.

**6. Android package name — your permanent app identity**
- **Blocks:** WP7 step 1. It cannot be changed after the first Play upload.
- **How to get:** the human decides. Suggest reverse-domain form, e.g. `com.<theirname>.awaaz`. Confirm with them before running `npx cap init`.
- **Where it goes:** `capacitor.config.json`, `android/app/build.gradle` (`applicationId`), and the Android package directories.
- **Sandbox fallback:** none — but it is a free choice, so ask once and proceed with the answer.

**7. A domain you control, with HTTPS**
- **Blocks:** `app-ads.txt` (§9 item 4) and the AdMob SSV callback (WP5 step 4).
- **How to get:** any registrar, or a free Cloudflare-fronted domain. Must serve `https://<domain>/app-ads.txt`.
- **Where it goes:** `app-ads.txt` at the domain root; the SSV callback URL is registered in the AdMob console, not in code.
- **Sandbox fallback:** skip SSV entirely and run with `DEV_ADS=1`. Note in your report that SSV is unverified and must be enabled before launch — an unverified rewarded callback means any client can grant itself free ad credits.

**8. Release signing keystore**
- **Blocks:** only the *release* AAB. Debug builds are fine without it.
- **How to get:** the human runs, and keeps the file and passwords safe forever:
  `keytool -genkey -v -keystore awaaz-release.jks -keyalg RSA -keysize 2048 -validity 10000 -alias awaaz`
- **Where it goes:** `android/keystore.properties` (git-ignored). **Never commit the keystore or its passwords.**
- **Sandbox fallback:** debug keystore. Build and test with `assembleDebug` until the real one exists.

**9. Google Play Console account — $25 one-time**
- **Blocks:** submission, and the 12-tester closed test.
- **How to get:** `play.google.com/console` → sign up. The human says this already exists; ask for confirmation of the account type (personal vs organisation) because it decides whether the 12-tester rule applies.
- **Sandbox fallback:** none needed — you never touch Play Console. Do not attempt to automate it.

**10. Hosting for the server**
- **Blocks:** §9 only. The app is useless without a reachable backend.
- **How to get:** Oracle Cloud Always Free (Ampere A1) or any small VPS. Requires a credit card for identity verification even on free tier.
- **Where it goes:** nothing in the repo except `scripts/daily_build.sh` and the systemd unit.
- **Sandbox fallback:** run `uvicorn` on localhost and point the Capacitor app at the LAN IP for device testing.

**11. Android SDK + JDK 17 on the build machine**
- **Blocks:** WP7 build steps.
- **How to get:** Android Studio (bundles SDK + JDK), or `sdkmanager` + a JDK 17 install.
- **Sandbox fallback:** if `./gradlew` cannot run in your environment, **say so immediately and clearly** rather than pretending the build succeeded. In that case deliver the complete Capacitor project plus exact build commands for the human to run, and mark WP7 as "code complete, build unverified".

**12. At least 12 real testers with Google accounts**
- **Blocks:** production access, not development.
- **How to get:** the human recruits from r/UPSC, r/Indian_Academia, r/SSB, and tester-swap communities. They must stay opted in for **14 continuous days**; dropping below 12 restarts the clock.
- **Sandbox fallback:** none. Development is unaffected.

### 11.4 Google's official test ad IDs

Use these until the real ones arrive. They serve real test ads, are safe to click, and **must be replaced before any release**.

| Purpose | ID |
|---|---|
| App ID | `ca-app-pub-3940256099942544~3347511713` |
| Rewarded | `ca-app-pub-3940256099942544/5224354917` |
| Native Advanced | `ca-app-pub-3940256099942544/2247696110` |
| Banner | `ca-app-pub-3940256099942544/6300978111` |
| Interstitial *(forbidden in this app — listed only so you do not use it by mistake)* | `ca-app-pub-3940256099942544/1033173712` |

Add a startup assertion: if `DEV_ADS=0` and any ad unit id matches `3940256099942544`, log a loud warning. Add a `--release` build check that refuses to package while test ids are present.

### 11.5 What only the human can do — say this plainly if asked

You cannot create accounts, pass identity verification, sign with their keystore, install on their phone, watch an ad actually render, or submit for review. If the human asks you to "just finish it", the correct response is the `NEEDED` block plus the specific list of what remains theirs. Do not fabricate completion.

### 11.6 What to report at the end of every work package

Exactly this, in this order, and nothing longer:

1. **Changed:** files touched, one line each.
2. **Acceptance:** each criterion from the WP, marked pass / fail / unverified, with the command or observation that proves it.
3. **Tests:** output line of `pytest -q`.
4. **Blocked:** the `NEEDED` blocks, or "none".
5. **Next:** the WP you are starting.

Mark anything you could not verify on a real device as **unverified**, not as passing. A WP reported as done with an unverified acceptance criterion is worse than an honest partial.

---

## 12. Out of scope — do not build

- Any payment, subscription, IAP, promo code, or price display.
- Interstitial or app-open ads.
- Banner ads inside content.
- Multiple API keys per provider, key rotation, or any quota-evasion logic.
- Camera / MediaPipe, alarm wrapper, push notifications, social features, leaderboards, accounts with passwords or email login.
- A framework migration. The frontend stays plain JS.

---

## 13. Order of work

1. **WP1** multi-tenancy — everything else assumes it.
2. **WP2 + WP3** global build and precomputed hints — the two biggest cost wins, and they are testable without the Play Store.
3. **WP8** cost guardrails — cheap to add now, painful to retrofit.
4. **WP5 + WP6** ads and email capture — testable in a browser with `DEV_ADS=1`.
5. **WP7** Capacitor + Play packaging — the long pole; start the Play Console and AdMob account setup in parallel on day one because address PIN verification takes 2–4 weeks in India and AdMob will not pay out below $100.
6. **WP4** cheaper thinking — do last among the cost work, since it changes score distribution and needs calibration.
7. **WP9** native ads — after launch, once retention data exists.

Report back after each WP with: what changed, which acceptance criteria pass, and the current `usage_daily` numbers for a simulated day.
