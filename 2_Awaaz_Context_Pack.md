# Awaaz — Context Pack for AI Coders

**Give this file to the coder as background. Pair it with `3_Awaaz_OneShot_Prompt.md`, which contains the actual build instructions and code.**

---

## 0. Rules for the AI coder (read first)

1. **Follow the plan literally.** Do not redesign. Do not substitute libraries. Do not add features that are not listed.
2. **No frameworks on the frontend.** No React, Vue, Tailwind, npm, bundlers, TypeScript. Plain files in `web/`.
3. **No Flutter/Dart, no native app.** This is a PWA.
4. **UI is e-ink minimal.** White background, black text, serif font, 1 px black borders. **No colours, no shadows, no rounded corners, no animations, no icons, no emoji.** Any CSS change must keep this.
5. **Never hard-code model names or secrets.** They live in `.env` → `server/config.py`.
6. **Keep files small and flat.** Do not create new folders or split modules unless told.
7. **Never call Groq from the browser.** The API key stays on the server.
8. **All hidden analysis stays server-side** until the user has attempted to think. `GET /api/stories/{id}` must never return `hidden` or `recall_questions`.
9. **Every network call must fail gracefully.** A broken RSS feed or article download is skipped, never a crash.
10. **After any change, run `python -m pytest -q`.** All tests must pass before you say you are done.
11. When unsure, **ask the user one short question** instead of guessing.

## 1. Product in one paragraph

Awaaz is a personal PWA that builds three skills: **current-affairs awareness, structured thinking, and impromptu speaking**. Each day it prepares three news dossiers (India / World / Wildcard). The user reads the facts, writes their own analysis (with a 4-level hint ladder instead of answers), then answers an interviewer question aloud with up to two follow-ups. Audio goes to Groq Whisper (word timestamps); delivery metrics are computed in code; content is graded by an LLM against the dossier. The app returns a score out of 100, what was missed, a stronger rewrite and one focus target for an immediate retry. Recall questions and prediction checks return days later.

## 2. Architecture

```
Phone (installed PWA)                    Server (Python, one process)                External
────────────────────                     ───────────────────────────                 ────────
web/index.html  ──HTTPS──►  FastAPI  /api/*  ────────────────────────────►  Groq  /chat/completions
web/app.js (hash router)    server/main.py                                          /audio/transcriptions
web/app.css                   │  │                                      ►  RSS feeds (The Hindu, IE, BBC…)
web/sw.js (network-first)     │  └─ pipeline.py (background thread)     ►  Article pages (trafilatura)
                              │      news.py  metrics.py  prompts.py
                              └─ SQLite  data/awaaz.db
Static files are served by the same FastAPI process (one port).
```

- **Auth:** header `X-Token` must equal `APP_TOKEN`. Token stored in the phone's `localStorage` after the first login.
- **Concurrency:** FastAPI sync endpoints run in a thread pool. The daily build runs in one background thread guarded by a lock.
- **Daily build trigger:** `GET /api/today` starts the build if fewer than 3 stories exist for today (max 2 automatic attempts per day; manual retry unlimited).

## 3. File map

```
awaaz/
├── .env.example          secrets and model ids
├── requirements.txt
├── run.sh                start server
├── server/
│   ├── config.py         ALL settings
│   ├── db.py             SQLite helpers + schema
│   ├── groq_client.py    chat_json(), transcribe()  (plain httpx, retries, 429 handling)
│   ├── news.py           RSS feeds list, headline fetch, article extraction
│   ├── prompts.py        ALL LLM prompts
│   ├── pipeline.py       headlines → pick → articles → dossier → DB
│   ├── metrics.py        fluency metrics from word timestamps (pure functions)
│   └── main.py           all HTTP routes
├── web/
│   ├── index.html  app.css  app.js  sw.js  manifest.webmanifest  icon-192.png  icon-512.png
├── scripts/
│   ├── make_icons.py     generates the two icons (stdlib only)
│   └── check_models.py   verifies model ids exist on Groq
└── tests/                test_metrics.py, test_smoke.py (Groq + network mocked)
```

## 4. Data model (SQLite)

| Table | Key columns | Purpose |
|---|---|---|
| `stories` | `day, slot(india/world/wildcard), title, dossier(JSON), sources(JSON), read_at, think_score, speak_score` | One row per daily story |
| `think_attempts` | `story_id, answers, hints, hints_used, result, score` | Every thinking attempt |
| `sessions` | `story_id, parent_id, focus, max_turns, score_json, total, fluency, finished_at` | One speaking session (retry = child via `parent_id`) |
| `turns` | `session_id, idx, question, transcript, words(JSON), metrics(JSON)` | One answered question |
| `predictions` | `story_id, text, check_after, outcome(happened/partly/no)` | User predictions |
| `recalls` | `story_id, due_day, interval_days, question, answer, grade` | Spaced recall (3, 7, 21 days) |

**Dossier JSON** (stored in `stories.dossier`):
`title, tag, what_happened[], background[], timeline[{when,event}], key_numbers[{label,value}], outlet_framing[{source,framing}], glossary[{term,meaning}], interview_question, recall_questions[], hidden{affected_areas[], stakeholders[{who,effect,direction}], worries[], upsides[], second_order[], arguments_for[], arguments_against[], what_to_watch[]}`

## 5. API reference

All under `/api`, header `X-Token` required except `/health`.

| Method & path | Body → Response (short) |
|---|---|
| `GET /health` | `{ok, version, llm, whisper}` |
| `POST /ingest` | start/retry today's build → `{started}` |
| `GET /today` | `{day, stories[], building, progress, error, recall_due, predictions_due[], streak}` |
| `GET /stories/{id}` | story **without** hidden analysis + `sources[]` |
| `POST /stories/{id}/read` | marks read |
| `POST /stories/{id}/hint` | `{field, level 1-4, current_text}` → `{hint}` or (level 4) `{reveal[]}` |
| `POST /stories/{id}/think` | `{answers{affected,stakeholders,worries,upsides,prediction}, hints{field:level}}` → `{parts, raw, penalty, hints_used, score, gaps[], strong_points[], second_order_nudge, steelman_prompt}` |
| `POST /stories/{id}/sessions` | `{focus?, parent_id?}` → `{id, question, max_turns, focus, title}` |
| `POST /sessions/{sid}/turns` | multipart `idx, question, audio` → `{transcript, metrics, followup, done}`; **422 `too_short`** if no speech |
| `POST /sessions/{sid}/finish` | → full session view with `result` |
| `GET /sessions/{sid}` | session, turns, `result`, `parent_total` |
| `POST /predictions/{id}/resolve` | `{outcome, note}` |
| `GET /recalls/{id}` · `POST /recalls/{id}/answer` | `{answer}` → `{score, feedback, key_points_missed, model_answer}` |
| `GET /progress` | sessions, thinks, predictions, recall average, streak |

## 6. Groq specifics (verified Dec 2026)

- Base URL: `https://api.groq.com/openai/v1` (OpenAI-compatible).
- **LLM:** `openai/gpt-oss-120b`. The older `llama-3.3-70b-versatile` and `llama-3.1-8b-instant` were **shut down on 16 Aug 2026**. If an LLM call returns "model not found", run `python scripts/check_models.py` and edit `LLM_MODEL` in `.env`.
- **Whisper:** `whisper-large-v3-turbo`. Request `response_format=verbose_json` and `timestamp_granularities[]=word` to receive `words:[{word,start,end}]`.
- **JSON mode:** `response_format={"type":"json_object"}`; the prompt must contain the word "JSON".
- **Reasoning models:** `reasoning_effort` ("low") is optional; the client drops it if the API rejects it.
- **Free-tier limits:** tokens-per-minute are tight. The client sleeps for the `retry-after` header on HTTP 429 (max 65 s) and retries up to 4 times. Article text is capped at 3,500 characters each for this reason.
- **Whisper hides fillers.** The `prompt` parameter is seeded with "Umm, uh, so, like, you know…" to encourage keeping them. Treat the filler count as a *lower bound*; pauses are the reliable signal.

## 7. Scoring formulas (exact)

```
fluency (0-100) = 0.3*pace + 0.3*pauses + 0.3*fillers + 0.1*repeats   (0 if < 10 words)
  pace    = 100 if 120<=wpm<=160; linear to 0 at 70 wpm and at 210 wpm
  pauses  = 100 - max(0, hesitations_per_min - 2)*12 - long_pauses*5      (pause >= 0.8s mid-sentence; long >= 2.0s)
  fillers = 100 - (hard + 0.5*soft) per 100 words * 12
  repeats = 100 - immediate_repeats per 100 words * 15

speaking total  = round(0.25*fluency) + structure(0-20) + accuracy(0-20) + coverage(0-15) + vocabulary(0-10) + argument(0-10)
thinking total  = max(0, breadth + depth + balance + evidence  -  min(20, 2 * sum(hint levels used)))   (each part 0-25)
```

Hard fillers: um, umm, uh, uhh, uhm, er, erm, hmm, hm, mm, mmm, ah, eh. Soft fillers: like, basically, actually, literally, right, okay, "you know", "i mean", "kind of", "sort of".

## 8. Design system (copy exactly)

```
background #ffffff   ink #000000   secondary text #555555   lines 1px solid #000
font: Charter, "Iowan Old Style", Georgia, "Times New Roman", serif; 18px / 1.6
headings: h1 1.55rem bold; h2 .8rem uppercase letter-spacing .18em with bottom border
buttons: 1px black border, white fill; .primary = black fill, white text; min-height 44px
cards (.item): full-width bordered block; active state inverts colours
bars: text characters  █ and ░  (10 cells)
recording indicator: black block with white text "● 01:23"
max content width 38rem, centered; padding 1rem; bottom padding 6rem
```

## 9. Common failures and fixes

| Symptom | Cause | Fix |
|---|---|---|
| Mic button does nothing / permission error | Page not on HTTPS | Use Tailscale Serve or Cloudflare Tunnel (`localhost` also works on the PC itself) |
| "Only N headlines fetched" | Internet or feed URLs broke | Edit `FEEDS` in `news.py`; failures are skipped per feed |
| 0 stories after build | Articles paywalled / LLM rate-limited | Wait a minute, Settings → "Fetch missing stories" |
| `LLM error 404 model_not_found` | Groq retired the model | `python scripts/check_models.py`, edit `.env` |
| 401 on every call | Token mismatch | Settings → Change token |
| Phone shows old UI | Cached shell | Settings → "Reload latest app files" |
| Whisper returns no words | Wrong audio format / empty | Check browser sends webm/m4a; file ≥ 2 KB |

## 10. Definition of done (MVP)

- [ ] `pytest -q` passes (7 tests).
- [ ] `./run.sh` starts; `http://localhost:8000` shows the login screen.
- [ ] With a real `GROQ_API_KEY`, opening Home builds 3 stories within ~3 minutes.
- [ ] Reading, thinking (with hints), speaking (3 questions), result, retry, recall all work on a phone over HTTPS.
- [ ] Screenshot of every screen is black on white with no colour.
- [ ] App installs to the home screen and opens full-screen.
