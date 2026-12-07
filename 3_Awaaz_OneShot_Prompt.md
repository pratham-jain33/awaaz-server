# Awaaz — One-Shot Build Prompt

> **How to use:** paste this entire file into your AI coder (WorkBuddy / OpenCode) as the first message, together with `2_Awaaz_Context_Pack.md`. It contains every file, complete. The code below was run and tested (7 passing tests, browser run with no JS errors) before being put here.

---

## ROLE

You are a careful junior engineer following a spec exactly. You do **not** redesign, rename, add libraries, or "improve" anything. If a step fails, fix that step only and tell the user what you changed.

## GOAL

Create the project `awaaz/` on the user's machine with **exactly** the files listed in section 3, with **exactly** the contents shown. Then run the checks in section 4 and report the results.

## 1. HARD RULES

1. Copy file contents **verbatim**. Do not reformat, shorten, "clean up", rename variables or reorder code.
2. Do not add dependencies beyond `requirements.txt`. No npm. No frontend framework. No TypeScript. No Tailwind.
3. Do not add comments, files, folders, features, or tests that are not listed.
4. UI must remain **black on white, serif, no colour, no shadows, no rounded corners, no animation, no icons/emoji**.
5. Never put an API key in code. Keys come only from `.env`.
6. If a file would be longer than your single-message limit, write it in two parts, but the final file must be byte-identical to the listing.
7. Do not run `pip install` globally; use a virtual environment as in step 2.
8. When finished, print the final directory tree and the output of the checks. Do not summarise from memory; show real command output.

## 2. SETUP COMMANDS (run in order)

```bash
mkdir awaaz && cd awaaz
mkdir -p server web scripts tests data
# ... create every file from section 3 ...
python3 -m venv .venv
. .venv/bin/activate            # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt pytest
cp .env.example .env            # then ask the user to open .env and fill GROQ_API_KEY and APP_TOKEN
chmod +x run.sh                 # Linux/macOS only
python scripts/make_icons.py    # creates web/icon-192.png and web/icon-512.png
```

Ask the user for two values and put them in `.env`:
- `GROQ_API_KEY` — from https://console.groq.com/keys (free)
- `APP_TOKEN` — any long random string; suggest: `python -c "import secrets; print(secrets.token_urlsafe(24))"`

## 3. FILES — create each one exactly as shown

Use the path in each heading. Language fences are only for display; do not put the ``` lines in the files. `server/__init__.py` and `tests/__init__.py` are intentionally **empty** files (create them empty).

### `requirements.txt`

```text
fastapi>=0.110
uvicorn>=0.29
httpx>=0.27
feedparser>=6.0
trafilatura>=1.9
python-multipart>=0.0.9
python-dotenv>=1.0
```

### `.env.example`

```bash
# --- required ---
GROQ_API_KEY=gsk_your_key_here
APP_TOKEN=change-this-to-a-long-random-string

# --- optional (defaults shown) ---
LLM_MODEL=openai/gpt-oss-120b
WHISPER_MODEL=whisper-large-v3-turbo
WHISPER_LANGUAGE=en
REASONING_EFFORT=low
APP_TZ=Asia/Kolkata
PORT=8000
```

### `.gitignore`

```text
.env
data/
__pycache__/
.venv/
*.pyc
```

### `run.sh`

```bash
#!/usr/bin/env bash
# Start Awaaz. First run: python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
cd "$(dirname "$0")"
[ -d .venv ] && . .venv/bin/activate
exec python -m uvicorn server.main:app --host 0.0.0.0 --port "${PORT:-8000}"
```

### `server/__init__.py`

```python

```

### `server/config.py`

```python
"""All settings live here. Everything is read from environment / .env."""
import os
from pathlib import Path
from dotenv import load_dotenv

BASE = Path(__file__).resolve().parent.parent
load_dotenv(BASE / ".env")

APP_VERSION = "0.1.0"

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
APP_TOKEN = os.getenv("APP_TOKEN", "")

# Model ids change often on Groq. Keep them in .env, never hard-code elsewhere.
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "whisper-large-v3-turbo")
WHISPER_LANGUAGE = os.getenv("WHISPER_LANGUAGE", "en")  # "" = auto-detect
REASONING_EFFORT = os.getenv("REASONING_EFFORT", "low")  # low|medium|high, "" = don't send

APP_TZ = os.getenv("APP_TZ", "Asia/Kolkata")
DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE / "data")))
DB_PATH = DATA_DIR / "awaaz.db"
WEB_DIR = BASE / "web"

GROQ_BASE = "https://api.groq.com/openai/v1"

STORIES_PER_DAY = 3
MAX_TURNS = 3            # main question + 2 follow-ups
MAX_TURNS_RETRY = 1      # focus retry = single turn
ARTICLE_CHARS = 3500     # per article sent to the LLM (free-tier token limits)
MIN_ARTICLE_CHARS = 600  # shorter extracts are treated as failed
MAX_ARTICLES_PER_STORY = 3
HEADLINE_MAX_AGE_HOURS = 40
RECALL_INTERVALS = (3, 7, 21)
PREDICTION_DAYS = 7
```

### `server/db.py`

```python
"""SQLite helpers. One short-lived connection per call; WAL mode."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS stories(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  day TEXT NOT NULL,
  slot TEXT NOT NULL,
  title TEXT NOT NULL,
  tag TEXT DEFAULT '',
  dossier TEXT NOT NULL,
  sources TEXT NOT NULL,
  read_at TEXT,
  think_score INTEGER,
  speak_score INTEGER,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_stories_day ON stories(day);

CREATE TABLE IF NOT EXISTS think_attempts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  story_id INTEGER NOT NULL,
  answers TEXT NOT NULL,
  hints TEXT NOT NULL,
  hints_used INTEGER NOT NULL DEFAULT 0,
  result TEXT NOT NULL,
  score INTEGER NOT NULL,
  day TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  story_id INTEGER NOT NULL,
  parent_id INTEGER,
  focus TEXT DEFAULT '',
  max_turns INTEGER NOT NULL,
  score_json TEXT,
  total INTEGER,
  fluency INTEGER,
  day TEXT NOT NULL,
  created_at TEXT NOT NULL,
  finished_at TEXT
);

CREATE TABLE IF NOT EXISTS turns(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id INTEGER NOT NULL,
  idx INTEGER NOT NULL,
  question TEXT NOT NULL,
  transcript TEXT NOT NULL,
  words TEXT NOT NULL,
  metrics TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS predictions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  story_id INTEGER NOT NULL,
  text TEXT NOT NULL,
  check_after TEXT NOT NULL,
  outcome TEXT,
  note TEXT DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS recalls(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  story_id INTEGER NOT NULL,
  due_day TEXT NOT NULL,
  interval_days INTEGER NOT NULL,
  question TEXT NOT NULL,
  answer TEXT,
  grade TEXT,
  done_at TEXT
);
"""


def init():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with conn() as c:
        c.executescript(SCHEMA)


@contextmanager
def conn():
    c = sqlite3.connect(config.DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    try:
        yield c
        c.commit()
    finally:
        c.close()


def rows(sql, args=()):
    with conn() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def row(sql, args=()):
    r = rows(sql, args)
    return r[0] if r else None


def run(sql, args=()):
    """Execute a write; returns lastrowid."""
    with conn() as c:
        return c.execute(sql, args).lastrowid


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def today() -> str:
    return datetime.now(ZoneInfo(config.APP_TZ)).strftime("%Y-%m-%d")


def add_days(day: str, n: int) -> str:
    from datetime import date, timedelta
    return (date.fromisoformat(day) + timedelta(days=n)).isoformat()


def j(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def unj(s, default=None):
    try:
        return json.loads(s) if s else default
    except Exception:
        return default
```

### `server/groq_client.py`

```python
"""Thin Groq client using plain httpx (OpenAI-compatible endpoints). No SDK needed."""
import json
import re
import time

import httpx

from . import config


class GroqError(Exception):
    pass


def _headers():
    if not config.GROQ_API_KEY:
        raise GroqError("GROQ_API_KEY is not set in .env")
    return {"Authorization": f"Bearer {config.GROQ_API_KEY}"}


def _sleep_for(resp: httpx.Response, attempt: int) -> float:
    ra = resp.headers.get("retry-after")
    try:
        if ra:
            return min(float(ra) + 1, 65)
    except ValueError:
        pass
    return min(2 ** attempt * 3, 65)


def _extract_json(text: str) -> dict:
    """Parse JSON even if the model wrapped it in code fences or added chatter."""
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
    try:
        return json.loads(text)
    except Exception:
        pass
    a, b = text.find("{"), text.rfind("}")
    if a != -1 and b > a:
        return json.loads(text[a:b + 1])
    raise ValueError("no JSON object found")


def chat_json(system: str, user: str, max_tokens: int = 3000, temperature: float = 0.3) -> dict:
    """Call the LLM and return a parsed JSON object. Retries on 429/5xx/bad JSON."""
    body = {
        "model": config.LLM_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": temperature,
        "max_completion_tokens": max_tokens,
        "response_format": {"type": "json_object"},
    }
    if config.REASONING_EFFORT:
        body["reasoning_effort"] = config.REASONING_EFFORT

    last_err = "unknown"
    for attempt in range(1, 5):
        try:
            r = httpx.post(f"{config.GROQ_BASE}/chat/completions", headers=_headers(),
                           json=body, timeout=120)
        except httpx.HTTPError as e:
            last_err = f"network: {e}"
            time.sleep(2 * attempt)
            continue

        if r.status_code == 429 or r.status_code >= 500:
            last_err = f"{r.status_code}: {r.text[:200]}"
            time.sleep(_sleep_for(r, attempt))
            continue
        if r.status_code == 400 and "reasoning_effort" in r.text and "reasoning_effort" in body:
            body.pop("reasoning_effort")  # model doesn't support it; retry without
            continue
        if r.status_code != 200:
            raise GroqError(f"LLM error {r.status_code}: {r.text[:300]}")

        try:
            content = r.json()["choices"][0]["message"]["content"]
            return _extract_json(content)
        except Exception as e:  # bad JSON -> ask again, stricter
            last_err = f"bad json: {e}"
            body["messages"][-1]["content"] = user + "\n\nReturn ONLY one valid JSON object. No prose."
            continue
    raise GroqError(f"LLM failed after retries: {last_err}")


def transcribe(audio: bytes, filename: str, content_type: str, prompt: str = "") -> dict:
    """Whisper on Groq. Returns {'text', 'words': [{'word','start','end'}], 'duration'}."""
    data = {
        "model": config.WHISPER_MODEL,
        "response_format": "verbose_json",
        "timestamp_granularities[]": ["word"],
        "temperature": "0",
    }
    if config.WHISPER_LANGUAGE:
        data["language"] = config.WHISPER_LANGUAGE
    if prompt:
        data["prompt"] = prompt[:600]

    last_err = "unknown"
    for attempt in range(1, 4):
        try:
            r = httpx.post(f"{config.GROQ_BASE}/audio/transcriptions", headers=_headers(),
                           data=data, files={"file": (filename, audio, content_type or "audio/webm")},
                           timeout=180)
        except httpx.HTTPError as e:
            last_err = f"network: {e}"
            time.sleep(2 * attempt)
            continue
        if r.status_code == 429 or r.status_code >= 500:
            last_err = f"{r.status_code}: {r.text[:200]}"
            time.sleep(_sleep_for(r, attempt))
            continue
        if r.status_code != 200:
            raise GroqError(f"Whisper error {r.status_code}: {r.text[:300]}")
        j = r.json()
        words = [{"word": w.get("word", ""), "start": float(w.get("start", 0)), "end": float(w.get("end", 0))}
                 for w in (j.get("words") or [])]
        return {"text": (j.get("text") or "").strip(), "words": words, "duration": float(j.get("duration") or 0)}
    raise GroqError(f"Whisper failed after retries: {last_err}")
```

### `server/metrics.py`

```python
"""Deterministic delivery metrics from Whisper word timestamps. No LLM involved."""
import re
from collections import Counter

PAUSE = 0.8        # seconds; a gap this long counts as a pause
LONG_PAUSE = 2.0   # seconds

HARD_FILLERS = {"um", "umm", "uh", "uhh", "uhm", "er", "erm", "hmm", "hm", "mm", "mmm", "ah", "eh"}
SOFT_1 = {"like", "basically", "actually", "literally", "right", "okay"}
SOFT_2 = {("you", "know"), ("i", "mean"), ("kind", "of"), ("sort", "of")}
STOP = set("""the a an and or but of to in on at for with by from is are was were be been being it this that
these those as not no i you he she we they them his her our their its my your will would can could should may
might do does did have has had so if then than there here what which who whom whose how why when where about
into over under also just very more most""".split())


def norm(w: str) -> str:
    return re.sub(r"[^a-z0-9']", "", (w or "").lower())


def mattr(tokens, window=50) -> float:
    """Moving-average type-token ratio: vocabulary variety that doesn't punish long answers."""
    n = len(tokens)
    if n == 0:
        return 0.0
    if n <= window:
        return len(set(tokens)) / n
    ratios = [len(set(tokens[i:i + window])) / window for i in range(n - window + 1)]
    return sum(ratios) / len(ratios)


def pace_score(wpm: float) -> float:
    if wpm <= 0:
        return 0.0
    if 120 <= wpm <= 160:
        return 100.0
    if wpm < 120:
        return max(0.0, 100 * (wpm - 70) / 50)
    return max(0.0, 100 * (210 - wpm) / 50)


def compute_metrics(turns) -> dict:
    """turns: list of word-lists, each word = {'word','start','end'}. Gaps are only measured inside a turn."""
    total_words = 0
    speaking = 0.0
    pauses = long_pauses = hesitations = 0
    pause_time = longest = 0.0
    hard = soft = repeats = 0
    detail = Counter()
    tokens = []

    for words in turns:
        ws = [(norm(w.get("word", "")), float(w.get("start", 0)), float(w.get("end", 0)), w.get("word", ""))
              for w in (words or [])]
        ws = [x for x in ws if x[0]]
        if not ws:
            continue
        total_words += len(ws)
        speaking += max(0.0, ws[-1][2] - ws[0][1])

        for i, (t, s, e, raw) in enumerate(ws):
            tokens.append(t)
            if t in HARD_FILLERS:
                hard += 1
                detail[t] += 1
            elif t in SOFT_1:
                soft += 1
                detail[t] += 1
            if i + 1 < len(ws) and (t, ws[i + 1][0]) in SOFT_2:
                soft += 1
                detail[t + " " + ws[i + 1][0]] += 1
            if i > 0 and t == ws[i - 1][0] and not t.isdigit():
                repeats += 1
            if i > 0:
                gap = s - ws[i - 1][2]
                if gap >= PAUSE:
                    pauses += 1
                    pause_time += gap
                    longest = max(longest, gap)
                    if gap >= LONG_PAUSE:
                        long_pauses += 1
                    prev_raw = ws[i - 1][3].strip()
                    if not prev_raw.endswith((".", "?", "!")):
                        hesitations += 1  # paused mid-sentence = probably searching for words

    minutes = speaking / 60 if speaking > 0 else 0
    wpm = total_words / minutes if minutes else 0.0
    per100 = lambda n: (n / total_words * 100) if total_words else 0.0
    per_min = lambda n: (n / minutes) if minutes else 0.0

    content = [t for t in tokens if t not in STOP and len(t) > 2]
    repeated_words = [w for w, c in Counter(content).most_common(5) if c >= 4]

    m = {
        "words": total_words,
        "speaking_seconds": round(speaking, 1),
        "wpm": round(wpm),
        "pauses": pauses,
        "long_pauses": long_pauses,
        "hesitations": hesitations,
        "pause_seconds": round(pause_time, 1),
        "longest_pause": round(longest, 1),
        "filler_hard": hard,
        "filler_soft": soft,
        "filler_detail": dict(detail.most_common(8)),
        "fillers_per_100": round(per100(hard + 0.5 * soft), 1),
        "repeats": repeats,
        "repeated_words": repeated_words,
        "vocab_variety": round(mattr(content), 2),
    }

    # --- fluency score 0-100 ---
    s_pace = pace_score(wpm)
    s_pause = max(0.0, 100 - max(0.0, per_min(hesitations) - 2) * 12 - long_pauses * 5)
    s_fill = max(0.0, 100 - per100(hard + 0.5 * soft) * 12)
    s_rep = max(0.0, 100 - per100(repeats) * 15)
    fluency = 0.3 * s_pace + 0.3 * s_pause + 0.3 * s_fill + 0.1 * s_rep if total_words >= 10 else 0.0
    m["fluency_parts"] = {"pace": round(s_pace), "pauses": round(s_pause),
                          "fillers": round(s_fill), "repeats": round(s_rep)}
    m["fluency"] = round(fluency)
    return m
```

### `server/prompts.py`

```python
"""All LLM prompts in one place. Every prompt demands JSON (Groq json mode requires the word JSON)."""

PICK_SYSTEM = """You are the news editor of a daily current-affairs study app for ONE Indian reader.
You get a numbered list of today's headlines from several outlets. Group headlines that are about the same
underlying story, then choose the 5 best stories to study in depth, in this priority order:
 1. "india"    - an Indian policy, law, economy, governance or court story with real consequences
 2. "world"    - a major international story that matters to India or the world order
 3. "wildcard" - something different: science, technology, environment, business or society
 4-5. extra backups of any slot (used if article download fails)
Prefer stories reported by MORE THAN ONE outlet. Avoid celebrity gossip, sports scores, crime-of-the-day,
horoscopes, and anything in the AVOID list (already studied recently).
Return ONLY a JSON object:
{"stories":[{"slot":"india|world|wildcard","title":"neutral descriptive title","why":"one line","article_ids":[ints from the list, 1-4 ids, ideally different outlets]}]}"""

DOSSIER_SYSTEM = """You are the editor of a current-affairs study app. One reader wants to understand a story deeply AND
train their own thinking. You receive the full text of 1-3 news articles about ONE story. Return ONE JSON object.

RULES
- "facts" part: use ONLY what the articles say. Never invent numbers, names or dates. If outlets disagree, show it in outlet_framing.
- "hidden" part: YOUR analysis, used later to grade the reader's own thinking. Items must be short (max 20 words each).
  Cover physical, economic, political, social and international angles where relevant. Be specific, not generic.
- Plain, simple English. Explain jargon in glossary.
- Never include opinions about which political party is right. Present arguments for and against fairly.

JSON SHAPE (all keys required; use [] or "" when unknown):
{
 "title": "neutral title",
 "tag": "policy|economy|world|science|environment|society|tech|other",
 "what_happened": ["3-6 short bullets"],
 "background": ["2-4 bullets of context a newcomer needs"],
 "timeline": [{"when":"date or period","event":"what happened"}],
 "key_numbers": [{"label":"what","value":"number with unit"}],
 "outlet_framing": [{"source":"outlet name","framing":"one sentence on emphasis or angle"}],
 "glossary": [{"term":"","meaning":""}],
 "interview_question": "One open question an interviewer would ask, e.g. 'What is your opinion on X and what are its consequences?'",
 "recall_questions": ["3 short factual-or-conceptual questions testing understanding of this story"],
 "hidden": {
   "affected_areas": ["places, sectors, systems, infrastructure that get affected"],
   "stakeholders": [{"who":"","effect":"","direction":"gain|lose|mixed"}],
   "worries": ["risks and negative consequences"],
   "upsides": ["benefits and positive consequences"],
   "second_order": ["A -> B -> C chains"],
   "arguments_for": ["strongest points supporters make"],
   "arguments_against": ["strongest points critics make"],
   "what_to_watch": ["what to watch next"]
 }
}"""

HINT_SYSTEM = """You are a Socratic thinking coach. The reader is analysing a news story and is stuck on ONE dimension.
You know the hidden analysis. NEVER give the full answer unless level is 4. Return ONLY JSON: {"hint":"..."}.
LEVELS
 1 = a LENS: one short question pointing at a way of looking (e.g. "Think about physical infrastructure.").  Max 20 words. No examples.
 2 = a CATEGORY with 1-2 examples (e.g. "Airports, railway stations... what else is like that?").        Max 30 words.
 3 = a PARTIAL answer: name exactly ONE missing item from the hidden analysis that the reader has not mentioned, then ask them to find the others. Max 40 words.
Do not repeat things the reader already wrote. Be warm and brief."""

THINK_SYSTEM = """You grade a reader's own analysis of a news story against a hidden reference analysis.
You are generous with valid ideas that are not in the reference. You are strict about vague or generic statements.
Return ONLY JSON:
{
 "breadth": int 0-25,     // how many distinct stakeholders/areas/angles covered
 "depth": int 0-25,       // cause->effect chains (second/third-order effects)
 "balance": int 0-25,     // both worries and upsides, both sides of the argument
 "evidence": int 0-25,    // uses concrete facts from the dossier instead of vague claims
 "gaps": [{"area":"short label","missing":"what they did not consider, phrased as a pointer, not a full answer"}],  // max 4
 "strong_points": ["max 3 things they did well"],
 "second_order_nudge": "one question pushing them one step further along a cause-effect chain",
 "steelman_prompt": "one sentence asking them to argue the best case for the side they seem to disagree with"
}
Do NOT reveal the whole reference. Gaps are pointers only. If the answers are empty, give 0 scores and encourage them."""

FOLLOWUP_SYSTEM = """You are a sharp but friendly interviewer on a current-affairs panel.
You see the story dossier (with hidden analysis) and what the candidate just said. Ask ONE follow-up question
that probes the most important thing they glossed over, got vague about, or missed. One or two sentences, spoken style,
no preamble. Do not reveal the answer. Return ONLY JSON: {"question":"..."}"""

JUDGE_SYSTEM = """You are a strict, fair speaking-and-content examiner for a current-affairs interview practice app.
You get the story dossier (facts + reference analysis) and the candidate's spoken answers (transcribed; Whisper may drop
filler words, ignore that). Grade ARGUMENT QUALITY, never the candidate's political stance.
Use the dossier as ground truth. If the candidate states something that contradicts it, list it under accuracy.errors.
Do not penalise correct information that is simply not in the dossier.
Be honest: average answers get 50-65, not 80+. Return ONLY JSON:
{
 "structure":  {"score": int 0-20, "comment": "was there a clear point, reasons, example, conclusion?"},
 "accuracy":   {"score": int 0-20, "comment": "", "errors": [{"said":"","correct":""}]},
 "coverage":   {"score": int 0-15, "comment": "how much of the key facts/angles they used", "missed": ["specific facts or angles from the dossier they left out"]},
 "vocabulary": {"score": int 0-10, "comment": "appropriateness and precision of words for a formal interview", "better_words": [{"used":"","try":""}]},
 "argument":   {"score": int 0-10, "comment": "quality of reasoning, counterpoints, consequences"},
 "what_i_missed": ["max 5 most important omissions, short"],
 "next_time_focus": "ONE single concrete target for the next attempt, e.g. 'Open with your stance in one sentence, then give exactly two reasons.'",
 "rewrite": "A strong 140-200 word spoken-style answer to the main question using Point-Reason-Example-Point structure, built from the candidate's own ideas plus the best missed ones."
}"""

RECALL_SYSTEM = """You grade a short recall answer about a news story studied earlier. Use the dossier as ground truth.
Be fair: partial credit is fine. Return ONLY JSON:
{"score": int 0-10, "feedback": "2 sentences max", "key_points_missed": ["max 3 short items"], "model_answer": "2-3 sentence ideal answer"}"""
```

### `server/news.py`

```python
"""RSS headline fetching and full-article extraction. Every network call is failure-tolerant."""
import re
import time
from datetime import datetime, timedelta, timezone

import feedparser
import httpx
import trafilatura

from . import config

# (outlet, feed url). If a feed breaks it is simply skipped. Edit freely.
FEEDS = [
    ("The Hindu", "https://www.thehindu.com/news/national/feeder/default.rss"),
    ("The Hindu", "https://www.thehindu.com/business/feeder/default.rss"),
    ("The Hindu", "https://www.thehindu.com/news/international/feeder/default.rss"),
    ("Indian Express", "https://indianexpress.com/section/india/feed/"),
    ("Indian Express", "https://indianexpress.com/section/world/feed/"),
    ("Indian Express", "https://indianexpress.com/section/business/feed/"),
    ("BBC", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("BBC", "https://feeds.bbci.co.uk/news/business/rss.xml"),
    ("The Guardian", "https://www.theguardian.com/world/rss"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
    ("NDTV", "https://feeds.feedburner.com/ndtvnews-top-stories"),
    ("Times of India", "https://timesofindia.indiatimes.com/rssfeedstopstories.cms"),
]

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
      "Accept": "*/*"}


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def parse_feed(content: bytes, outlet: str, max_age_hours: int, per_feed: int) -> list[dict]:
    parsed = feedparser.parse(content)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
    out = []
    for e in parsed.entries[: per_feed * 2]:
        title, link = _clean(e.get("title", "")), e.get("link", "")
        if not title or not link:
            continue
        pub = e.get("published_parsed") or e.get("updated_parsed")
        if pub:
            dt = datetime.fromtimestamp(time.mktime(pub), tz=timezone.utc)
            if dt < cutoff:
                continue
        out.append({"source": outlet, "title": title, "url": link, "summary": _clean(e.get("summary", ""))[:200]})
        if len(out) >= per_feed:
            break
    return out


def fetch_headlines(max_age_hours: int = config.HEADLINE_MAX_AGE_HOURS, per_feed: int = 12, total: int = 110) -> list[dict]:
    items, seen = [], set()
    with httpx.Client(headers=UA, follow_redirects=True, timeout=15) as client:
        for outlet, url in FEEDS:
            try:
                r = client.get(url)
                r.raise_for_status()
                batch = parse_feed(r.content, outlet, max_age_hours, per_feed)
            except Exception as e:
                print(f"[news] feed failed {outlet} {url}: {e}")
                continue
            for it in batch:
                key = re.sub(r"[^a-z0-9]", "", it["title"].lower())[:60]
                if key in seen:
                    continue
                seen.add(key)
                items.append(it)
    items = items[:total]
    for i, it in enumerate(items):
        it["id"] = i
    return items


def fetch_article_text(url: str) -> str:
    """Download a page and extract the main article text. Returns '' on any failure."""
    try:
        r = httpx.get(url, headers=UA, follow_redirects=True, timeout=20)
        if r.status_code != 200:
            return ""
        text = trafilatura.extract(r.text, include_comments=False, include_tables=False, favor_precision=True)
        return (text or "").strip()
    except Exception as e:
        print(f"[news] article failed {url}: {e}")
        return ""
```

### `server/pipeline.py`

```python
"""Daily pipeline: headlines -> LLM picks stories -> download articles -> LLM writes dossier -> save.
Runs in a background thread, started lazily the first time the app is opened each day."""
import threading
import traceback

from . import config, db, news, prompts
from .groq_client import chat_json

STATE = {"running": False, "error": None, "progress": ""}
AUTO_ATTEMPTS: dict = {}  # day -> number of automatic build attempts (stops endless retry loops)
_LOCK = threading.Lock()
SLOT_ORDER = {"india": 0, "world": 1, "wildcard": 2}


def normalize_dossier(d: dict, fallback_title: str) -> dict:
    """Guarantee every key the frontend reads exists with the right type."""
    def lst(x):
        return x if isinstance(x, list) else []
    h = d.get("hidden") if isinstance(d.get("hidden"), dict) else {}
    out = {
        "title": str(d.get("title") or fallback_title),
        "tag": str(d.get("tag") or "other"),
        "what_happened": [str(x) for x in lst(d.get("what_happened"))],
        "background": [str(x) for x in lst(d.get("background"))],
        "timeline": [x for x in lst(d.get("timeline")) if isinstance(x, dict)],
        "key_numbers": [x for x in lst(d.get("key_numbers")) if isinstance(x, dict)],
        "outlet_framing": [x for x in lst(d.get("outlet_framing")) if isinstance(x, dict)],
        "glossary": [x for x in lst(d.get("glossary")) if isinstance(x, dict)],
        "interview_question": str(d.get("interview_question") or f"What is your opinion on this: {fallback_title}? Explain the consequences."),
        "recall_questions": [str(x) for x in lst(d.get("recall_questions"))] or [f"Explain in your own words: {fallback_title}"],
        "hidden": {
            "affected_areas": [str(x) for x in lst(h.get("affected_areas"))],
            "stakeholders": [x for x in lst(h.get("stakeholders")) if isinstance(x, dict)],
            "worries": [str(x) for x in lst(h.get("worries"))],
            "upsides": [str(x) for x in lst(h.get("upsides"))],
            "second_order": [str(x) for x in lst(h.get("second_order"))],
            "arguments_for": [str(x) for x in lst(h.get("arguments_for"))],
            "arguments_against": [str(x) for x in lst(h.get("arguments_against"))],
            "what_to_watch": [str(x) for x in lst(h.get("what_to_watch"))],
        },
    }
    return out


def pick_stories(headlines: list[dict], avoid_titles: list[str]) -> list[dict]:
    lines = "\n".join(f"[{h['id']}] {h['source']} | {h['title']}" for h in headlines)
    avoid = "\n".join(f"- {t}" for t in avoid_titles) or "(none)"
    user = f"HEADLINES:\n{lines}\n\nAVOID (studied recently):\n{avoid}"
    data = chat_json(prompts.PICK_SYSTEM, user, max_tokens=2500, temperature=0.2)
    valid_ids = {h["id"] for h in headlines}
    picks = []
    for s in data.get("stories", []):
        ids = [i for i in s.get("article_ids", []) if isinstance(i, int) and i in valid_ids]
        if ids and s.get("title"):
            slot = s.get("slot") if s.get("slot") in SLOT_ORDER else "wildcard"
            picks.append({"slot": slot, "title": str(s["title"]), "article_ids": ids})
    return picks


def gather_articles(pick: dict, by_id: dict) -> list[dict]:
    """Download up to N articles for a story, preferring different outlets."""
    seen_sources, arts = set(), []
    for h in (by_id[i] for i in pick["article_ids"]):
        if len(arts) >= config.MAX_ARTICLES_PER_STORY:
            break
        if h["source"] in seen_sources and len(arts) >= 1:
            continue
        text = news.fetch_article_text(h["url"])
        if len(text) < config.MIN_ARTICLE_CHARS:
            continue
        seen_sources.add(h["source"])
        arts.append({"source": h["source"], "title": h["title"], "url": h["url"],
                     "text": text[: config.ARTICLE_CHARS]})
    return arts


def make_dossier(title: str, articles: list[dict]) -> dict:
    body = "\n\n".join(f"=== ARTICLE {i + 1} | {a['source']} | {a['url']} ===\n{a['text']}"
                       for i, a in enumerate(articles))
    d = chat_json(prompts.DOSSIER_SYSTEM, f"STORY HINT: {title}\n\n{body}", max_tokens=4000, temperature=0.3)
    return normalize_dossier(d, title)


def build_today() -> int:
    """Create missing stories for today. Returns number of stories now present."""
    day = db.today()
    have = db.rows("SELECT slot FROM stories WHERE day=?", (day,))
    if len(have) >= config.STORIES_PER_DAY:
        return len(have)

    STATE["progress"] = "Fetching headlines"
    headlines = news.fetch_headlines()
    if len(headlines) < 10:
        raise RuntimeError(f"Only {len(headlines)} headlines fetched. Check internet / feeds.")
    by_id = {h["id"]: h for h in headlines}

    recent = [r["title"] for r in db.rows("SELECT title FROM stories WHERE day>=? ORDER BY id DESC", (db.add_days(day, -7),))]
    STATE["progress"] = "Choosing stories"
    picks = pick_stories(headlines, recent)
    picks.sort(key=lambda p: SLOT_ORDER[p["slot"]])

    have_slots = {r["slot"] for r in have}
    made = len(have)
    for p in picks:
        if made >= config.STORIES_PER_DAY:
            break
        if p["slot"] in have_slots and p["slot"] != "wildcard":
            continue
        STATE["progress"] = f"Reading: {p['title'][:60]}"
        arts = gather_articles(p, by_id)
        if not arts:
            continue
        try:
            STATE["progress"] = f"Writing dossier: {p['title'][:50]}"
            d = make_dossier(p["title"], arts)
        except Exception:
            traceback.print_exc()
            continue
        sources = [{"source": a["source"], "title": a["title"], "url": a["url"]} for a in arts]
        db.run("INSERT INTO stories(day,slot,title,tag,dossier,sources,created_at) VALUES(?,?,?,?,?,?,?)",
               (day, p["slot"], d["title"], d["tag"], db.j(d), db.j(sources), db.now_utc()))
        have_slots.add(p["slot"])
        made += 1
    return made


def start_background(auto: bool = False) -> bool:
    """Start build in a thread unless one is running. auto=True is capped at 2 tries per day."""
    with _LOCK:
        if STATE["running"]:
            return False
        day = db.today()
        if auto:
            if AUTO_ATTEMPTS.get(day, 0) >= 2:
                return False
            AUTO_ATTEMPTS[day] = AUTO_ATTEMPTS.get(day, 0) + 1
        STATE.update(running=True, error=None, progress="Starting")

    def work():
        try:
            n = build_today()
            if n == 0:
                STATE["error"] = "No stories could be built. Try again in a few minutes."
        except Exception as e:
            traceback.print_exc()
            STATE["error"] = str(e)[:300]
        finally:
            STATE["running"] = False
            STATE["progress"] = ""

    threading.Thread(target=work, daemon=True).start()
    return True


if __name__ == "__main__":  # python -m server.pipeline  -> pre-build today's stories (cron friendly)
    db.init()
    print("stories today:", build_today())
```

### `server/main.py`

```python
"""FastAPI app: JSON API under /api, static PWA served from /web."""
import hmac
from typing import Literal, Optional

from fastapi import APIRouter, Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, db, pipeline, prompts
from .groq_client import GroqError, chat_json, transcribe
from .metrics import compute_metrics

db.init()
app = FastAPI(title="Awaaz")


def auth(x_token: str = Header(default="")):
    if config.APP_TOKEN and not hmac.compare_digest(x_token, config.APP_TOKEN):
        raise HTTPException(401, "bad token")


api = APIRouter(prefix="/api", dependencies=[Depends(auth)])


# ---------------------------------------------------------------- helpers
def clamp(v, lo, hi) -> int:
    try:
        return max(lo, min(hi, int(round(float(v)))))
    except Exception:
        return lo


def get_story(story_id: int) -> dict:
    s = db.row("SELECT * FROM stories WHERE id=?", (story_id,))
    if not s:
        raise HTTPException(404, "story not found")
    s["dossier"] = db.unj(s["dossier"], {})
    s["sources"] = db.unj(s["sources"], [])
    return s


def public_dossier(d: dict) -> dict:
    """Everything except the hidden analysis (reader must think first)."""
    return {k: v for k, v in d.items() if k not in ("hidden", "recall_questions")}


def llm_or_502(*a, **kw) -> dict:
    try:
        return chat_json(*a, **kw)
    except GroqError as e:
        raise HTTPException(502, str(e))


# ---------------------------------------------------------------- health / ingest / today
@app.get("/api/health")
def health():
    return {"ok": True, "version": config.APP_VERSION, "llm": config.LLM_MODEL, "whisper": config.WHISPER_MODEL}


@api.post("/ingest")
def ingest():
    return {"started": pipeline.start_background(auto=False)}


def streak() -> int:
    days = {r["day"] for r in db.rows("SELECT DISTINCT day FROM sessions WHERE finished_at IS NOT NULL")}
    d = db.today()
    if d not in days:
        d = db.add_days(d, -1)
    n = 0
    while d in days:
        n += 1
        d = db.add_days(d, -1)
    return n


@api.get("/today")
def today():
    day = db.today()
    stories = db.rows("SELECT id,slot,title,tag,read_at,think_score,speak_score FROM stories WHERE day=? ORDER BY id", (day,))
    if len(stories) < config.STORIES_PER_DAY and not pipeline.STATE["error"]:
        pipeline.start_background(auto=True)
    recall = db.row("""SELECT r.id, r.question, s.title FROM recalls r JOIN stories s ON s.id=r.story_id
                       WHERE r.done_at IS NULL AND r.due_day<=? ORDER BY r.due_day LIMIT 1""", (day,))
    preds = db.rows("""SELECT p.id, p.text, s.title FROM predictions p JOIN stories s ON s.id=p.story_id
                       WHERE p.outcome IS NULL AND p.check_after<=? ORDER BY p.check_after LIMIT 3""", (day,))
    return {
        "day": day,
        "stories": stories,
        "building": pipeline.STATE["running"],
        "progress": pipeline.STATE["progress"],
        "error": pipeline.STATE["error"],
        "recall_due": recall,
        "predictions_due": preds,
        "streak": streak(),
    }


# ---------------------------------------------------------------- story / think
@api.get("/stories/{story_id}")
def story(story_id: int):
    s = get_story(story_id)
    return {"id": s["id"], "slot": s["slot"], "day": s["day"], "title": s["title"], "read_at": s["read_at"],
            "think_score": s["think_score"], "speak_score": s["speak_score"],
            "dossier": public_dossier(s["dossier"]), "sources": s["sources"]}


@api.post("/stories/{story_id}/read")
def mark_read(story_id: int):
    get_story(story_id)
    db.run("UPDATE stories SET read_at=COALESCE(read_at,?) WHERE id=?", (db.now_utc(), story_id))
    return {"ok": True}


FIELD_KEYS = {"affected": "affected_areas", "stakeholders": "stakeholders", "worries": "worries",
              "upsides": "upsides", "prediction": "what_to_watch"}


class HintIn(BaseModel):
    field: Literal["affected", "stakeholders", "worries", "upsides", "prediction"]
    level: int = Field(ge=1, le=4)
    current_text: str = ""


def _fmt_ref(items) -> list[str]:
    out = []
    for x in items:
        if isinstance(x, dict):
            out.append(f"{x.get('who', '')}: {x.get('effect', '')} ({x.get('direction', '')})")
        else:
            out.append(str(x))
    return out


@api.post("/stories/{story_id}/hint")
def hint(story_id: int, body: HintIn):
    s = get_story(story_id)
    ref = _fmt_ref(s["dossier"]["hidden"].get(FIELD_KEYS[body.field], []))
    if body.level == 4:
        return {"level": 4, "reveal": ref}
    user = (f"STORY: {s['title']}\nFACTS: {' | '.join(s['dossier']['what_happened'])}\n"
            f"DIMENSION: {body.field}\nLEVEL: {body.level}\nREFERENCE (hidden): {ref}\n"
            f"READER HAS WRITTEN SO FAR: {body.current_text or '(nothing yet)'}")
    d = llm_or_502(prompts.HINT_SYSTEM, user, max_tokens=300, temperature=0.4)
    return {"level": body.level, "hint": str(d.get("hint", "Think about who is directly affected."))}


class ThinkIn(BaseModel):
    answers: dict[str, str]
    hints: dict[str, int] = {}


@api.post("/stories/{story_id}/think")
def think(story_id: int, body: ThinkIn):
    s = get_story(story_id)
    answers = {k: (body.answers.get(k) or "").strip() for k in FIELD_KEYS}
    user = (f"STORY: {s['title']}\nFACTS:\n- " + "\n- ".join(s["dossier"]["what_happened"]) +
            f"\n\nREFERENCE ANALYSIS (hidden from reader): {db.j(s['dossier']['hidden'])}\n\n"
            "READER'S ANSWERS:\n" + "\n".join(f"[{k}] {v or '(blank)'}" for k, v in answers.items()))
    d = llm_or_502(prompts.THINK_SYSTEM, user, max_tokens=1200, temperature=0.2)
    parts = {k: clamp(d.get(k, 0), 0, 25) for k in ("breadth", "depth", "balance", "evidence")}
    raw = sum(parts.values())
    hints_used = sum(clamp(v, 0, 4) for v in body.hints.values())
    penalty = min(20, 2 * hints_used)
    score = max(0, raw - penalty)
    result = {
        "parts": parts, "raw": raw, "penalty": penalty, "hints_used": hints_used, "score": score,
        "gaps": [g for g in d.get("gaps", []) if isinstance(g, dict)][:4],
        "strong_points": [str(x) for x in d.get("strong_points", [])][:3],
        "second_order_nudge": str(d.get("second_order_nudge", "")),
        "steelman_prompt": str(d.get("steelman_prompt", "")),
    }
    day = db.today()
    db.run("INSERT INTO think_attempts(story_id,answers,hints,hints_used,result,score,day,created_at) VALUES(?,?,?,?,?,?,?,?)",
           (story_id, db.j(answers), db.j(body.hints), hints_used, db.j(result), score, day, db.now_utc()))
    db.run("UPDATE stories SET think_score=?, read_at=COALESCE(read_at,?) WHERE id=?", (score, db.now_utc(), story_id))
    pred = answers.get("prediction", "")
    if pred and not db.row("SELECT id FROM predictions WHERE story_id=? AND text=?", (story_id, pred)):
        db.run("INSERT INTO predictions(story_id,text,check_after,created_at) VALUES(?,?,?,?)",
               (story_id, pred, db.add_days(day, config.PREDICTION_DAYS), db.now_utc()))
    return result


@api.get("/stories/{story_id}/think")
def think_latest(story_id: int):
    a = db.row("SELECT result FROM think_attempts WHERE story_id=? ORDER BY id DESC LIMIT 1", (story_id,))
    return {"result": db.unj(a["result"]) if a else None}


# ---------------------------------------------------------------- speaking sessions
class SessionIn(BaseModel):
    focus: str = ""
    parent_id: Optional[int] = None


@api.post("/stories/{story_id}/sessions")
def new_session(story_id: int, body: SessionIn):
    s = get_story(story_id)
    max_turns = config.MAX_TURNS_RETRY if body.focus else config.MAX_TURNS
    sid = db.run("INSERT INTO sessions(story_id,parent_id,focus,max_turns,day,created_at) VALUES(?,?,?,?,?,?)",
                 (story_id, body.parent_id, body.focus, max_turns, db.today(), db.now_utc()))
    return {"id": sid, "question": s["dossier"]["interview_question"], "max_turns": max_turns,
            "focus": body.focus, "title": s["title"]}


def get_session(sid: int) -> dict:
    sess = db.row("SELECT * FROM sessions WHERE id=?", (sid,))
    if not sess:
        raise HTTPException(404, "session not found")
    return sess


@api.post("/sessions/{sid}/turns")
def add_turn(sid: int, idx: int = Form(...), question: str = Form(...), audio: UploadFile = File(...)):
    sess = get_session(sid)
    if sess["finished_at"]:
        raise HTTPException(400, "session already finished")
    s = get_story(sess["story_id"])
    data = audio.file.read()
    if len(data) < 2000:
        raise HTTPException(422, "too_short")
    try:
        tr = transcribe(data, audio.filename or "audio.webm", audio.content_type or "audio/webm",
                        prompt=f"Umm, uh, so, like, you know, I mean, basically... {s['title']}.")
    except GroqError as e:
        raise HTTPException(502, str(e))
    if len(tr["words"]) < 8 and len(tr["text"].split()) < 8:
        raise HTTPException(422, "too_short")

    db.run("DELETE FROM turns WHERE session_id=? AND idx>=?", (sid, idx))  # allows redo
    m = compute_metrics([tr["words"]])
    turn_id = db.run("INSERT INTO turns(session_id,idx,question,transcript,words,metrics,created_at) VALUES(?,?,?,?,?,?,?)",
                     (sid, idx, question, tr["text"], db.j(tr["words"]), db.j(m), db.now_utc()))

    followup = None
    if idx + 1 < sess["max_turns"]:
        user = (f"STORY: {s['title']}\nFACTS: {' | '.join(s['dossier']['what_happened'])}\n"
                f"REFERENCE: {db.j(s['dossier']['hidden'])}\nQUESTION JUST ASKED: {question}\nCANDIDATE SAID: {tr['text']}")
        try:
            followup = str(chat_json(prompts.FOLLOWUP_SYSTEM, user, max_tokens=250, temperature=0.5).get("question", ""))
        except GroqError:
            pass
        followup = followup or "Can you give me a concrete example, and tell me who is affected most?"
    return {"turn_id": turn_id, "transcript": tr["text"],
            "metrics": {k: m[k] for k in ("wpm", "pauses", "filler_hard", "filler_soft", "fluency", "words")},
            "followup": followup, "done": followup is None}


@api.post("/sessions/{sid}/finish")
def finish(sid: int):
    sess = get_session(sid)
    if sess["finished_at"]:
        return session_view(sid)
    s = get_story(sess["story_id"])
    turns = db.rows("SELECT * FROM turns WHERE session_id=? ORDER BY idx", (sid,))
    if not turns:
        raise HTTPException(400, "no turns recorded")
    metrics = compute_metrics([db.unj(t["words"], []) for t in turns])
    qa = "\n\n".join(f"INTERVIEWER: {t['question']}\nCANDIDATE: {t['transcript']}" for t in turns)
    focus = f"\nThe candidate was trying to improve ONE thing this time: {sess['focus']}. Comment on it in next_time_focus." if sess["focus"] else ""
    user = (f"DOSSIER FACTS: {db.j(public_dossier(s['dossier']))}\nREFERENCE ANALYSIS: {db.j(s['dossier']['hidden'])}\n\n"
            f"TRANSCRIPT:\n{qa}{focus}\n\nTarget length of a good answer: about 90-120 seconds per question. "
            f"Delivery stats for context (do not grade them): {metrics['wpm']} wpm, {metrics['words']} words.")
    j = llm_or_502(prompts.JUDGE_SYSTEM, user, max_tokens=3500, temperature=0.2)

    def part(name, mx):
        p = j.get(name) if isinstance(j.get(name), dict) else {}
        return {**p, "score": clamp(p.get("score", 0), 0, mx), "max": mx}

    parts = {"structure": part("structure", 20), "accuracy": part("accuracy", 20), "coverage": part("coverage", 15),
             "vocabulary": part("vocabulary", 10), "argument": part("argument", 10)}
    fluency_pts = round(metrics["fluency"] * 0.25)
    total = fluency_pts + sum(p["score"] for p in parts.values())
    result = {
        "total": total, "fluency_points": fluency_pts, "fluency_max": 25, "parts": parts, "metrics": metrics,
        "what_i_missed": [str(x) for x in j.get("what_i_missed", [])][:5],
        "next_time_focus": str(j.get("next_time_focus", "")),
        "rewrite": str(j.get("rewrite", "")),
    }
    db.run("UPDATE sessions SET score_json=?, total=?, fluency=?, finished_at=? WHERE id=?",
           (db.j(result), total, metrics["fluency"], db.now_utc(), sid))
    db.run("UPDATE stories SET speak_score=? WHERE id=?", (total, s["id"]))
    if not sess["focus"] and not db.row("SELECT id FROM recalls WHERE story_id=?", (s["id"],)):
        qs = s["dossier"]["recall_questions"]
        for i, days in enumerate(config.RECALL_INTERVALS):
            db.run("INSERT INTO recalls(story_id,due_day,interval_days,question) VALUES(?,?,?,?)",
                   (s["id"], db.add_days(db.today(), days), days, qs[i % len(qs)]))
    return session_view(sid)


@api.get("/sessions/{sid}")
def session_view(sid: int):
    sess = get_session(sid)
    s = get_story(sess["story_id"])
    turns = db.rows("SELECT idx,question,transcript,metrics FROM turns WHERE session_id=? ORDER BY idx", (sid,))
    for t in turns:
        t["metrics"] = db.unj(t["metrics"], {})
    parent_total = None
    if sess["parent_id"]:
        p = db.row("SELECT total FROM sessions WHERE id=?", (sess["parent_id"],))
        parent_total = p["total"] if p else None
    return {"id": sid, "story_id": s["id"], "title": s["title"], "focus": sess["focus"],
            "max_turns": sess["max_turns"], "finished": bool(sess["finished_at"]), "turns": turns,
            "result": db.unj(sess["score_json"]), "parent_total": parent_total,
            "question": s["dossier"]["interview_question"]}


# ---------------------------------------------------------------- predictions / recall / progress
class ResolveIn(BaseModel):
    outcome: Literal["happened", "partly", "no"]
    note: str = ""


@api.post("/predictions/{pid}/resolve")
def resolve_prediction(pid: int, body: ResolveIn):
    db.run("UPDATE predictions SET outcome=?, note=? WHERE id=?", (body.outcome, body.note, pid))
    return {"ok": True}


@api.get("/recalls/{rid}")
def recall_get(rid: int):
    r = db.row("SELECT r.*, s.title FROM recalls r JOIN stories s ON s.id=r.story_id WHERE r.id=?", (rid,))
    if not r:
        raise HTTPException(404, "recall not found")
    return {"id": r["id"], "title": r["title"], "question": r["question"], "done": bool(r["done_at"]),
            "grade": db.unj(r["grade"]), "answer": r["answer"]}


class RecallIn(BaseModel):
    answer: str


@api.post("/recalls/{rid}/answer")
def recall_answer(rid: int, body: RecallIn):
    r = db.row("SELECT * FROM recalls WHERE id=?", (rid,))
    if not r:
        raise HTTPException(404, "recall not found")
    s = get_story(r["story_id"])
    user = (f"DOSSIER: {db.j(public_dossier(s['dossier']))}\nREFERENCE: {db.j(s['dossier']['hidden'])}\n"
            f"QUESTION: {r['question']}\nREADER ANSWER: {body.answer or '(blank)'}")
    d = llm_or_502(prompts.RECALL_SYSTEM, user, max_tokens=600, temperature=0.2)
    grade = {"score": clamp(d.get("score", 0), 0, 10), "feedback": str(d.get("feedback", "")),
             "key_points_missed": [str(x) for x in d.get("key_points_missed", [])][:3],
             "model_answer": str(d.get("model_answer", ""))}
    db.run("UPDATE recalls SET answer=?, grade=?, done_at=? WHERE id=?", (body.answer, db.j(grade), db.now_utc(), rid))
    return grade


@api.get("/progress")
def progress():
    sess = db.rows("SELECT id,day,total,fluency,focus,score_json FROM sessions WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 30")
    for x in sess:
        m = (db.unj(x.pop("score_json"), {}) or {}).get("metrics", {})
        x["wpm"], x["fillers_per_100"], x["words"] = m.get("wpm"), m.get("fillers_per_100"), m.get("words")
    thinks = db.rows("SELECT story_id,day,score,hints_used FROM think_attempts ORDER BY id DESC LIMIT 30")
    pred = db.rows("SELECT outcome, COUNT(*) n FROM predictions WHERE outcome IS NOT NULL GROUP BY outcome")
    recs = [db.unj(r["grade"], {}).get("score") for r in db.rows("SELECT grade FROM recalls WHERE grade IS NOT NULL")]
    recs = [x for x in recs if x is not None]
    return {"sessions": sess, "thinks": thinks, "predictions": {p["outcome"]: p["n"] for p in pred},
            "recall_avg": round(sum(recs) / len(recs), 1) if recs else None, "recall_n": len(recs), "streak": streak()}


# ---------------------------------------------------------------- app wiring
app.include_router(api)


@app.middleware("http")
async def no_cache(request, call_next):
    resp = await call_next(request)
    if not request.url.path.startswith("/api"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


app.mount("/", StaticFiles(directory=str(config.WEB_DIR), html=True), name="web")
```

### `web/index.html`

```html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <meta name="theme-color" content="#ffffff">
  <meta name="apple-mobile-web-app-capable" content="yes">
  <link rel="manifest" href="/manifest.webmanifest">
  <link rel="icon" href="/icon-192.png">
  <link rel="apple-touch-icon" href="/icon-192.png">
  <link rel="stylesheet" href="/app.css">
  <title>Awaaz</title>
</head>
<body>
  <header>
    <a class="brand" href="#/">AWAAZ</a>
    <nav><a href="#/progress">Progress</a> <a href="#/settings">Settings</a></nav>
  </header>
  <main id="app">Loading…</main>
  <script src="/app.js" type="module"></script>
</body>
</html>
```

### `web/app.css`

```css
/* E-ink look: white paper, black ink, serif type, hairlines. No colour, no shadows, no radius, no animation. */
:root { --ink:#000; --paper:#fff; --soft:#555; --line:#000; }
* { box-sizing: border-box; border-radius: 0; }
html { background: var(--paper); color: var(--ink); }
body {
  margin: 0 auto; max-width: 38rem; padding: 1rem 1rem 6rem;
  font: 18px/1.6 Charter, "Iowan Old Style", Georgia, "Times New Roman", serif;
  -webkit-text-size-adjust: 100%;
}
header { display:flex; justify-content:space-between; align-items:baseline; border-bottom:1px solid var(--line); padding-bottom:.5rem; margin-bottom:1.5rem; }
.brand { font-weight:700; letter-spacing:.25em; text-decoration:none; color:var(--ink); }
nav a { margin-left:1rem; font-size:.85rem; }
a { color: var(--ink); text-decoration: underline; text-underline-offset: 3px; }
h1 { font-size:1.55rem; line-height:1.25; margin:.2rem 0 1rem; font-weight:700; }
h2 { font-size:.8rem; letter-spacing:.18em; text-transform:uppercase; margin:2rem 0 .6rem; padding-bottom:.25rem; border-bottom:1px solid var(--line); font-weight:700; }
p { margin:.5rem 0; }
ul { padding-left:1.1rem; margin:.4rem 0; } li { margin:.3rem 0; }
.soft { color: var(--soft); font-size:.9rem; }
.label { font-size:.75rem; letter-spacing:.15em; text-transform:uppercase; color:var(--soft); }
.row { display:flex; gap:.75rem; flex-wrap:wrap; margin:1rem 0; }
button, .btn {
  font: inherit; font-size:.95rem; background:var(--paper); color:var(--ink);
  border:1px solid var(--line); padding:.6rem 1rem; cursor:pointer; text-decoration:none; display:inline-block;
  min-height:44px; -webkit-appearance:none;
}
button.primary, .btn.primary { background:var(--ink); color:var(--paper); }
button:disabled { opacity:.4; }
button:active { background:var(--ink); color:var(--paper); }
textarea, input[type=password], input[type=text] {
  width:100%; font:inherit; font-size:1rem; padding:.6rem; border:1px solid var(--line); background:var(--paper); color:var(--ink);
}
textarea { min-height:5.5rem; resize:vertical; }
.item { display:block; text-decoration:none; color:var(--ink); border:1px solid var(--line); padding:.8rem 1rem; margin:.7rem 0; }
.item:active { background:var(--ink); color:var(--paper); }
.item .t { font-weight:700; display:block; margin:.1rem 0; }
.item .m { font-size:.85rem; color:inherit; opacity:.75; }
table { width:100%; border-collapse:collapse; font-size:.95rem; }
td, th { border-bottom:1px solid var(--line); padding:.35rem .2rem; text-align:left; vertical-align:top; }
td.n, th.n { text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }
.big { font-size:3.2rem; line-height:1; font-weight:700; }
.box { border:1px solid var(--line); padding:.8rem 1rem; margin:.8rem 0; }
.hint { border-left:3px solid var(--ink); padding:.2rem .8rem; margin:.5rem 0; }
.field { margin:1.2rem 0; }
.field .top { display:flex; justify-content:space-between; align-items:center; }
.rec { display:inline-block; background:var(--ink); color:var(--paper); padding:.1rem .6rem; font-variant-numeric:tabular-nums; }
.bar { font-family: monospace; letter-spacing:-1px; }
.q { font-size:1.35rem; line-height:1.4; margin:1rem 0 1.5rem; }
.center { text-align:center; }
.recbtn { width:100%; min-height:72px; font-size:1.1rem; }
details { border-bottom:1px solid var(--line); padding:.5rem 0; } summary { cursor:pointer; }
@media (prefers-reduced-motion: no-preference) { * { transition:none !important; animation:none !important; } }
```

### `web/app.js`

```javascript
// Awaaz frontend: vanilla JS, hash router, no build step, no dependencies.
const $app = document.getElementById("app");
let timer = null; // polling timer, cleared on every route change

// ------------------------------------------------------------------ helpers
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const li = (arr) => (arr && arr.length ? `<ul>${arr.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : `<p class="soft">—</p>`);
const bar = (v, max) => `<span class="bar">${"█".repeat(Math.round((v / max) * 10))}${"░".repeat(10 - Math.round((v / max) * 10))}</span>`;
const fmtTime = (s) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const go = (hash) => { location.hash = hash; };

async function api(path, { method = "GET", body, form } = {}) {
  const token = localStorage.getItem("awaaz_token") || "";
  const opts = { method, headers: { "X-Token": token } };
  if (form) opts.body = form;
  else if (body) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  let res;
  try { res = await fetch("/api" + path, opts); }
  catch { throw new Error("Cannot reach the server. Is it running / are you online?"); }
  if (res.status === 401) { go("#/login"); throw new Error("login"); }
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); msg = j.detail || msg; } catch {}
    const e = new Error(msg); e.status = res.status; throw e;
  }
  return res.json();
}

function fail(e) {
  if (e.message === "login") return;
  $app.innerHTML = `<h1>Something went wrong</h1><p>${esc(e.message)}</p><div class="row"><a class="btn" href="#/">Home</a><button onclick="location.reload()">Reload</button></div>`;
}

// ------------------------------------------------------------------ views
async function login() {
  $app.innerHTML = `<h1>Enter your token</h1><p class="soft">The APP_TOKEN from your server's .env file. Stored on this device only.</p>
  <input id="tok" type="password" autocomplete="off" placeholder="token"><div class="row"><button class="primary" id="save">Save</button></div>`;
  document.getElementById("save").onclick = () => { localStorage.setItem("awaaz_token", document.getElementById("tok").value.trim()); go("#/"); };
}

async function home() {
  const d = await api("/today");
  const date = new Date(d.day + "T00:00:00").toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" });
  const status = (s) => s.speak_score != null ? `spoken · ${s.speak_score}/100` : s.think_score != null ? `thought · ${s.think_score}/100` : s.read_at ? "read" : "unread";
  const slotName = { india: "India", world: "World", wildcard: "Wildcard" };
  let html = `<p class="label">${esc(date)}${d.streak ? ` · streak ${d.streak}` : ""}</p><h1>Today</h1>`;
  html += d.stories.map((s) => `<a class="item" href="#/story/${s.id}"><span class="m">${slotName[s.slot] || s.slot} · ${esc(status(s))}</span><span class="t">${esc(s.title)}</span></a>`).join("");
  if (d.building) html += `<p class="soft">Preparing stories… ${esc(d.progress)}<br>This takes 1–2 minutes the first time each day.</p>`;
  else if (d.error) html += `<div class="box"><p>${esc(d.error)}</p><button id="retry">Try again</button></div>`;
  else if (d.stories.length < 3) html += `<div class="row"><button id="retry">Fetch remaining stories</button></div>`;
  if (d.recall_due) html += `<h2>Recall</h2><a class="item" href="#/recall/${d.recall_due.id}"><span class="m">from: ${esc(d.recall_due.title)}</span><span class="t">${esc(d.recall_due.question)}</span></a>`;
  if (d.predictions_due.length) {
    html += `<h2>Check your predictions</h2>` + d.predictions_due.map((p) => `<div class="box"><p class="soft">${esc(p.title)}</p><p>“${esc(p.text)}”</p>
      <div class="row" data-pred="${p.id}"><button data-o="happened">Happened</button><button data-o="partly">Partly</button><button data-o="no">Didn’t</button></div></div>`).join("");
  }
  $app.innerHTML = html;
  const retry = document.getElementById("retry");
  if (retry) retry.onclick = async () => { await api("/ingest", { method: "POST" }); home().catch(fail); };
  $app.querySelectorAll("[data-pred] button").forEach((b) => b.onclick = async () => {
    await api(`/predictions/${b.parentElement.dataset.pred}/resolve`, { method: "POST", body: { outcome: b.dataset.o } });
    home().catch(fail);
  });
  if (d.building) timer = setTimeout(() => home().catch(fail), 4000);
}

async function story(id) {
  const s = await api(`/stories/${id}`);
  const d = s.dossier;
  let h = `<p class="label">${esc(s.slot)} · ${esc(s.day)}</p><h1>${esc(s.title)}</h1>`;
  h += `<h2>What happened</h2>${li(d.what_happened)}<h2>Background</h2>${li(d.background)}`;
  if (d.timeline.length) h += `<h2>Timeline</h2><table>${d.timeline.map((t) => `<tr><td style="width:28%">${esc(t.when)}</td><td>${esc(t.event)}</td></tr>`).join("")}</table>`;
  if (d.key_numbers.length) h += `<h2>Key numbers</h2><table>${d.key_numbers.map((t) => `<tr><td>${esc(t.label)}</td><td class="n">${esc(t.value)}</td></tr>`).join("")}</table>`;
  if (d.outlet_framing.length) h += `<h2>How outlets framed it</h2>${li(d.outlet_framing.map((o) => `${o.source}: ${o.framing}`))}`;
  if (d.glossary.length) h += `<h2>Terms</h2>${li(d.glossary.map((g) => `${g.term} — ${g.meaning}`))}`;
  h += `<h2>Sources</h2><ul>${s.sources.map((x) => `<li><a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.source)}</a> — ${esc(x.title)}</li>`).join("")}</ul>`;
  h += `<div class="row"><a class="btn primary" href="#/story/${id}/think">Now think →</a>${s.think_score != null ? `<a class="btn" href="#/story/${id}/speak">Speak</a>` : ""}<a class="btn" href="#/">Back</a></div>`;
  $app.innerHTML = h;
  api(`/stories/${id}/read`, { method: "POST" }).catch(() => {});
}

const FIELDS = [
  ["affected", "What gets affected?", "Places, sectors, systems, infrastructure…"],
  ["stakeholders", "Who gains, who loses?", "Government, states, industry, ordinary people, other countries…"],
  ["worries", "What worries you?", "Risks, side effects, what could go wrong…"],
  ["upsides", "What could be good?", "Benefits, opportunities, who is helped…"],
  ["prediction", "Your prediction", "What happens next? Checked after 7 days."],
];

async function think(id) {
  const s = await api(`/stories/${id}`);
  const levels = {}; // field -> highest hint level used
  let h = `<p class="label">Think first</p><h1>${esc(s.title)}</h1><p class="soft">Write your own analysis before seeing anything. Short phrases are fine. Hints cost points.</p>`;
  h += FIELDS.map(([k, label, ph]) => `<div class="field" data-f="${k}"><div class="top"><strong>${label}</strong>${k === "prediction" ? "" : `<button data-hint="${k}">Hint</button>`}</div>
    <textarea id="f-${k}" placeholder="${esc(ph)}"></textarea><div id="h-${k}"></div></div>`).join("");
  h += `<div class="row"><button class="primary" id="submit">Check my thinking</button><a class="btn" href="#/story/${id}">Back to facts</a></div><div id="result"></div>`;
  $app.innerHTML = h;

  $app.querySelectorAll("[data-hint]").forEach((b) => b.onclick = async () => {
    const k = b.dataset.hint;
    const level = Math.min(4, (levels[k] || 0) + 1);
    b.disabled = true; b.textContent = "…";
    try {
      const r = await api(`/stories/${id}/hint`, { method: "POST", body: { field: k, level, current_text: document.getElementById(`f-${k}`).value } });
      levels[k] = level;
      const box = document.getElementById(`h-${k}`);
      box.innerHTML += `<div class="hint"><span class="label">hint ${level}/4</span><br>${r.reveal ? li(r.reveal) : esc(r.hint)}</div>`;
      b.textContent = level >= 4 ? "Revealed" : `Hint ${level + 1}`;
      b.disabled = level >= 4;
    } catch (e) { b.textContent = "Hint"; b.disabled = false; alert(e.message); }
  });

  document.getElementById("submit").onclick = async (ev) => {
    const answers = {}; FIELDS.forEach(([k]) => answers[k] = document.getElementById(`f-${k}`).value);
    ev.target.disabled = true; ev.target.textContent = "Checking…";
    try {
      const r = await api(`/stories/${id}/think`, { method: "POST", body: { answers, hints: levels } });
      const p = r.parts;
      document.getElementById("result").innerHTML = `<h2>Your thinking</h2><p class="big">${r.score}<span class="soft" style="font-size:1rem"> / 100</span></p>
        <p class="soft">${r.raw} raw − ${r.penalty} for ${r.hints_used} hint step(s)</p>
        <table><tr><td>Breadth</td><td class="n">${p.breadth}/25</td><td>${bar(p.breadth, 25)}</td></tr>
        <tr><td>Depth</td><td class="n">${p.depth}/25</td><td>${bar(p.depth, 25)}</td></tr>
        <tr><td>Balance</td><td class="n">${p.balance}/25</td><td>${bar(p.balance, 25)}</td></tr>
        <tr><td>Evidence</td><td class="n">${p.evidence}/25</td><td>${bar(p.evidence, 25)}</td></tr></table>
        ${r.strong_points.length ? `<h2>Done well</h2>${li(r.strong_points)}` : ""}
        <h2>What you didn’t consider</h2>${r.gaps.length ? `<ul>${r.gaps.map((g) => `<li><strong>${esc(g.area)}</strong> — ${esc(g.missing)}</li>`).join("")}</ul>` : li([])}
        <h2>Go one step further</h2><p>${esc(r.second_order_nudge)}</p><p>${esc(r.steelman_prompt)}</p>
        <div class="row"><a class="btn primary" href="#/story/${id}/speak">Speak about it →</a><a class="btn" href="#/">Home</a></div>`;
      ev.target.style.display = "none";
      document.getElementById("result").scrollIntoView();
    } catch (e) { ev.target.disabled = false; ev.target.textContent = "Check my thinking"; alert(e.message); }
  };
}

// ---- speaking: record -> upload -> follow-up -> ... -> finish
async function speakNew(storyId, params) {
  const s = await api(`/stories/${storyId}/sessions`, { method: "POST", body: { focus: params.get("focus") || "", parent_id: params.get("parent") ? Number(params.get("parent")) : null } });
  location.replace(`#/speak/${s.id}?q=${encodeURIComponent(s.question)}&max=${s.max_turns}&focus=${encodeURIComponent(s.focus || "")}`);
}

async function speak(sid, params) {
  let idx = 0;
  let question = params.get("q") || "";
  const max = Number(params.get("max") || 3);
  const focus = params.get("focus") || "";
  let stream, rec, chunks = [], t0 = 0, tick = null, blob = null, ext = "webm";

  function ui(state, extra = "") {
    const head = `<p class="label">Question ${idx + 1} of ${max}</p>${focus ? `<div class="box"><span class="label">Focus this time</span><br>${esc(focus)}</div>` : ""}<p class="q">${esc(question)}</p>`;
    if (state === "idle") $app.innerHTML = head + `<p class="soft">Aim for 90–120 seconds. Structure: point → reasons → example → conclusion.</p><button class="primary recbtn" id="rec">● Start speaking</button>${extra}`;
    if (state === "recording") $app.innerHTML = head + `<p class="center"><span class="rec" id="clock">● 00:00</span></p><button class="primary recbtn" id="stop">■ Stop</button>`;
    if (state === "review") $app.innerHTML = head + `<p class="center soft">Recorded ${fmtTime((Date.now() - t0) / 1000)}.</p><div class="row"><button class="primary" id="send">Send</button><button id="redo">Redo</button></div>${extra}`;
    if (state === "busy") $app.innerHTML = head + `<p class="center">${esc(extra)}</p>`;
    bind();
  }

  function bind() {
    const $ = (i) => document.getElementById(i);
    if ($("rec")) $("rec").onclick = start;
    if ($("stop")) $("stop").onclick = stop;
    if ($("redo")) $("redo").onclick = () => ui("idle");
    if ($("send")) $("send").onclick = send;
    if ($("next")) $("next").onclick = () => { question = $("next").dataset.q; idx += 1; ui("idle"); };
    if ($("finish")) $("finish").onclick = finish;
  }

  async function start() {
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch { alert("Microphone blocked. Allow it in the browser/site settings. (HTTPS is required.)"); return; }
    const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"].find((m) => window.MediaRecorder && MediaRecorder.isTypeSupported(m)) || "";
    ext = mime.includes("mp4") ? "m4a" : mime.includes("ogg") ? "ogg" : "webm";
    rec = new MediaRecorder(stream, mime ? { mimeType: mime } : {});
    chunks = [];
    rec.ondataavailable = (e) => e.data.size && chunks.push(e.data);
    rec.onstop = () => { blob = new Blob(chunks, { type: rec.mimeType || "audio/webm" }); stream.getTracks().forEach((t) => t.stop()); };
    rec.start(1000);
    t0 = Date.now();
    ui("recording");
    tick = setInterval(() => { const c = document.getElementById("clock"); if (c) c.textContent = "● " + fmtTime((Date.now() - t0) / 1000); }, 500);
  }

  function stop() { clearInterval(tick); rec.stop(); setTimeout(() => ui("review", (Date.now() - t0) < 15000 ? `<p class="soft center">That was short. Redo for a better score?</p>` : ""), 300); }

  async function send() {
    ui("busy", "Transcribing…");
    const form = new FormData();
    form.append("idx", idx); form.append("question", question); form.append("audio", blob, `turn${idx}.${ext}`);
    try {
      const r = await api(`/sessions/${sid}/turns`, { method: "POST", form });
      const m = r.metrics;
      const summary = `<div class="box"><span class="label">You said</span><p class="soft">${esc(r.transcript)}</p><p class="soft">${m.words} words · ${m.wpm} wpm · fillers ${m.filler_hard}+${m.filler_soft} · pauses ${m.pauses}</p></div>`;
      if (r.done) $app.innerHTML = `<p class="label">Done speaking</p>${summary}<div class="row"><button class="primary" id="finish">Get my score</button></div>`;
      else $app.innerHTML = `<p class="label">Follow-up</p>${summary}<p class="q">${esc(r.followup)}</p><div class="row"><button class="primary" id="next" data-q="${esc(r.followup)}">Answer follow-up</button><button id="finish">Skip, score me now</button></div>`;
      bind();
    } catch (e) {
      ui("review", `<p class="center">${esc(e.message === "too_short" ? "I couldn’t hear enough speech. Try again, closer to the mic." : e.message)}</p>`);
    }
  }

  async function finish() {
    $app.innerHTML = `<p class="center">Scoring… this takes a few seconds.</p>`;
    try { await api(`/sessions/${sid}/finish`, { method: "POST" }); go(`#/session/${sid}`); }
    catch (e) { fail(e); }
  }

  ui("idle");
}

async function session(sid) {
  const s = await api(`/sessions/${sid}`);
  if (!s.finished) { go(`#/speak/${sid}?q=${encodeURIComponent(s.question)}&max=${s.max_turns}`); return; }
  const r = s.result, p = r.parts, m = r.metrics;
  const delta = s.parent_total != null ? ` <span class="soft" style="font-size:1rem">(${r.total - s.parent_total >= 0 ? "+" : ""}${r.total - s.parent_total} vs last try)</span>` : "";
  const row = (name, o) => `<tr><td>${name}</td><td class="n">${o.score}/${o.max}</td><td>${bar(o.score, o.max)}</td></tr>`;
  let h = `<p class="label">Result</p><h1>${esc(s.title)}</h1><p class="big">${r.total}<span class="soft" style="font-size:1rem"> / 100</span>${delta}</p>
    <table>${row("Fluency", { score: r.fluency_points, max: 25 })}${row("Structure", p.structure)}${row("Accuracy", p.accuracy)}${row("Coverage", p.coverage)}${row("Vocabulary", p.vocabulary)}${row("Argument", p.argument)}</table>`;
  h += `<h2>Next time, one target</h2><div class="box"><strong>${esc(r.next_time_focus)}</strong></div>`;
  h += `<h2>What you missed</h2>${li(r.what_i_missed)}`;
  const errs = (p.accuracy.errors || []).filter((e) => e && e.said);
  if (errs.length) h += `<h2>Inaccuracies</h2><ul>${errs.map((e) => `<li>You said “${esc(e.said)}”. Correct: ${esc(e.correct)}</li>`).join("")}</ul>`;
  const bw = (p.vocabulary.better_words || []).filter((e) => e && e.used);
  if (bw.length) h += `<h2>Better words</h2><ul>${bw.map((e) => `<li>${esc(e.used)} → <strong>${esc(e.try)}</strong></li>`).join("")}</ul>`;
  h += `<h2>Delivery</h2><table>
    <tr><td>Pace</td><td class="n">${m.wpm} wpm</td><td class="soft">ideal 120–160</td></tr>
    <tr><td>Words</td><td class="n">${m.words}</td><td class="soft">${Math.round(m.speaking_seconds)}s speaking</td></tr>
    <tr><td>Fillers</td><td class="n">${m.filler_hard} + ${m.filler_soft}</td><td class="soft">${esc(Object.entries(m.filler_detail).map(([k, v]) => `${k}×${v}`).join(" "))}</td></tr>
    <tr><td>Pauses ≥0.8s</td><td class="n">${m.pauses}</td><td class="soft">${m.hesitations} mid-sentence · longest ${m.longest_pause}s</td></tr>
    <tr><td>Repeated words</td><td class="n">${m.repeats}</td><td class="soft">${esc((m.repeated_words || []).join(", "))}</td></tr>
    <tr><td>Vocabulary variety</td><td class="n">${m.vocab_variety}</td><td class="soft">0–1, higher is richer</td></tr></table>
    <p class="soft">Whisper often hides “um/uh”, so pauses are a more reliable signal than the filler count.</p>`;
  h += `<h2>A stronger version</h2><div class="box"><p>${esc(r.rewrite)}</p></div>`;
  h += `<h2>What you said</h2>${s.turns.map((t) => `<details><summary>${esc(t.question)}</summary><p class="soft">${esc(t.transcript)}</p></details>`).join("")}`;
  h += `<div class="row"><a class="btn primary" href="#/story/${s.story_id}/speak?focus=${encodeURIComponent(r.next_time_focus)}&parent=${sid}">Retry with this focus</a><a class="btn" href="#/">Home</a></div>`;
  $app.innerHTML = h;
}

async function recall(rid) {
  const r = await api(`/recalls/${rid}`);
  if (r.done) { $app.innerHTML = recallResult(r, r.grade); return; }
  $app.innerHTML = `<p class="label">Recall · ${esc(r.title)}</p><p class="q">${esc(r.question)}</p><textarea id="ans" placeholder="Answer from memory. Don’t look back."></textarea>
    <div class="row"><button class="primary" id="go">Check</button><a class="btn" href="#/">Skip</a></div>`;
  document.getElementById("go").onclick = async (ev) => {
    ev.target.disabled = true; ev.target.textContent = "Checking…";
    try { const g = await api(`/recalls/${rid}/answer`, { method: "POST", body: { answer: document.getElementById("ans").value } }); $app.innerHTML = recallResult(r, g); }
    catch (e) { ev.target.disabled = false; ev.target.textContent = "Check"; alert(e.message); }
  };
}
const recallResult = (r, g) => `<p class="label">Recall · ${esc(r.title)}</p><p class="q">${esc(r.question)}</p><p class="big">${g.score}<span class="soft" style="font-size:1rem"> / 10</span></p>
  <p>${esc(g.feedback)}</p>${g.key_points_missed.length ? `<h2>Missed</h2>${li(g.key_points_missed)}` : ""}<h2>Model answer</h2><div class="box">${esc(g.model_answer)}</div><div class="row"><a class="btn primary" href="#/">Home</a></div>`;

async function progress() {
  const p = await api("/progress");
  const sRows = p.sessions.map((s) => `<tr><td>${esc(s.day.slice(5))}</td><td class="n">${s.total}</td><td>${bar(s.total, 100)}</td><td class="n">${s.wpm ?? "–"}</td><td class="n">${s.fillers_per_100 ?? "–"}</td></tr>`).join("");
  const tRows = p.thinks.map((t) => `<tr><td>${esc(t.day.slice(5))}</td><td class="n">${t.score}</td><td>${bar(t.score, 100)}</td><td class="n">${t.hints_used}</td></tr>`).join("");
  const pr = p.predictions; const pt = (pr.happened || 0) + (pr.partly || 0) + (pr.no || 0);
  $app.innerHTML = `<h1>Progress</h1><p class="soft">Streak: ${p.streak} day(s)</p>
    <h2>Speaking</h2>${sRows ? `<table><tr><th>Day</th><th class="n">Score</th><th></th><th class="n">wpm</th><th class="n">fill/100</th></tr>${sRows}</table>` : `<p class="soft">No sessions yet.</p>`}
    <h2>Thinking</h2>${tRows ? `<table><tr><th>Day</th><th class="n">Score</th><th></th><th class="n">Hints</th></tr>${tRows}</table>` : `<p class="soft">No attempts yet.</p>`}
    <h2>Predictions</h2><p>${pt ? `${pr.happened || 0} happened · ${pr.partly || 0} partly · ${pr.no || 0} didn’t (of ${pt})` : "None checked yet."}</p>
    <h2>Recall</h2><p>${p.recall_avg != null ? `Average ${p.recall_avg}/10 over ${p.recall_n} answers` : "None yet."}</p>`;
}

async function settings() {
  let h = { version: "?", llm: "?", whisper: "?" };
  try { h = await (await fetch("/api/health")).json(); } catch {}
  $app.innerHTML = `<h1>Settings</h1><p class="soft">Version ${esc(h.version)} · LLM ${esc(h.llm)} · Whisper ${esc(h.whisper)}</p>
    <div class="row"><button id="rebuild">Fetch missing stories now</button><button id="tok">Change token</button><button id="upd">Reload latest app files</button></div>
    <p class="soft">Install: browser menu → “Add to Home screen” / “Install app”.</p>`;
  document.getElementById("rebuild").onclick = async () => { await api("/ingest", { method: "POST" }); go("#/"); };
  document.getElementById("tok").onclick = () => { localStorage.removeItem("awaaz_token"); go("#/login"); };
  document.getElementById("upd").onclick = async () => { for (const k of await caches.keys()) await caches.delete(k); location.reload(); };
}

// ------------------------------------------------------------------ router
const routes = [
  [/^\/login$/, login],
  [/^\/?$/, home],
  [/^\/story\/(\d+)$/, story],
  [/^\/story\/(\d+)\/think$/, think],
  [/^\/story\/(\d+)\/speak$/, speakNew],
  [/^\/speak\/(\d+)$/, speak],
  [/^\/session\/(\d+)$/, session],
  [/^\/recall\/(\d+)$/, recall],
  [/^\/progress$/, progress],
  [/^\/settings$/, settings],
];

async function route() {
  clearTimeout(timer);
  const raw = location.hash.replace(/^#/, "") || "/";
  const [path, query = ""] = raw.split("?");
  const params = new URLSearchParams(query);
  if (!localStorage.getItem("awaaz_token") && path !== "/login") { go("#/login"); return; }
  for (const [re, fn] of routes) {
    const m = path.match(re);
    if (m) { window.scrollTo(0, 0); try { await fn(...m.slice(1), params); } catch (e) { fail(e); } return; }
  }
  $app.innerHTML = `<h1>Not found</h1><a class="btn" href="#/">Home</a>`;
}
window.addEventListener("hashchange", route);
route();
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
```

### `web/sw.js`

```javascript
// Network-first service worker: you always get the latest files when online; cache only as offline fallback.
// Bump nothing to update the app: just edit files and reload. API calls are never cached.
const CACHE = "awaaz-shell";
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.pathname.startsWith("/api")) return;
  e.respondWith(
    fetch(e.request).then((res) => {
      const copy = res.clone();
      caches.open(CACHE).then((c) => c.put(e.request, copy));
      return res;
    }).catch(() => caches.match(e.request))
  );
});
```

### `web/manifest.webmanifest`

```json
{
  "name": "Awaaz",
  "short_name": "Awaaz",
  "start_url": "/",
  "display": "standalone",
  "background_color": "#ffffff",
  "theme_color": "#ffffff",
  "icons": [
    {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
    {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}
  ]
}
```

### `scripts/make_icons.py`

```python
"""Generate icon-192.png and icon-512.png with the standard library only (black square, white 'A' block shape)."""
import struct, zlib, sys
from pathlib import Path

def png(size: int, path: Path):
    def px(x, y):
        u, v = x / size, y / size
        # white 'A': two slanted strokes + crossbar, drawn as a simple inverted-V
        left = abs(u - (0.5 - (v - 0.2) * 0.45)) < 0.07
        right = abs(u - (0.5 + (v - 0.2) * 0.45)) < 0.07
        bar = 0.55 < v < 0.63 and 0.32 < u < 0.68
        return 255 if (0.2 < v < 0.82 and (left or right)) or bar else 0
    raw = b"".join(b"\x00" + bytes(px(x, y) for x in range(size) for _ in (0,)) for y in range(size))
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    data = chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + data)

web = Path(__file__).resolve().parent.parent / "web"
for s in (192, 512):
    png(s, web / f"icon-{s}.png")
print("icons written")
```

### `scripts/check_models.py`

```python
"""Run this when things break: confirms your model ids still exist on Groq. Usage: python scripts/check_models.py"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import httpx
from server import config

r = httpx.get(f"{config.GROQ_BASE}/models", headers={"Authorization": f"Bearer {config.GROQ_API_KEY}"}, timeout=30)
r.raise_for_status()
ids = sorted(m["id"] for m in r.json()["data"])
print("Available models:\n  " + "\n  ".join(ids))
for name, val in (("LLM_MODEL", config.LLM_MODEL), ("WHISPER_MODEL", config.WHISPER_MODEL)):
    print(f"{name}={val}: {'OK' if val in ids else 'NOT FOUND - edit .env'}")
```

### `tests/__init__.py`

```python

```

### `tests/test_metrics.py`

```python
from server.metrics import compute_metrics, pace_score


def mk(n, gap=0.1, dur=0.3, filler_at=()):
    t, out = 0.0, []
    for i in range(n):
        out.append({"word": "um" if i in filler_at else f"w{i}", "start": t, "end": t + dur})
        t += dur + gap
    return out


def test_clean_speech_scores_high():
    m = compute_metrics([mk(150, gap=0.1)])  # ~150 wpm
    assert 140 <= m["wpm"] <= 160 and m["fluency"] >= 90 and m["pauses"] == 0


def test_fillers_and_pauses_hurt():
    w = mk(150, gap=0.1, filler_at=range(0, 150, 10))
    w[70]["start"] += 3; w[70]["end"] += 3
    m = compute_metrics([w])
    assert m["filler_hard"] == 15 and m["long_pauses"] >= 1 and m["fluency"] < 75


def test_empty():
    assert compute_metrics([[]])["fluency"] == 0


def test_pace_curve():
    assert pace_score(140) == 100 and pace_score(70) == 0 and pace_score(210) == 0
```

### `tests/test_smoke.py`

```python
"""End-to-end smoke test with Groq and the network mocked. Run: pytest -q"""
import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["APP_TOKEN"] = "t"
os.environ["GROQ_API_KEY"] = "x"

from fastapi.testclient import TestClient  # noqa: E402

from server import main, news, pipeline  # noqa: E402

H = {"X-Token": "t"}
client = TestClient(main.app)

DOSSIER = {"title": "Delimitation explained", "tag": "policy", "what_happened": ["Bill tabled", "Seats change"],
           "background": ["Census based"], "timeline": [{"when": "2026", "event": "tabled"}],
           "key_numbers": [{"label": "Seats", "value": "543"}], "outlet_framing": [{"source": "The Hindu", "framing": "x"}],
           "glossary": [{"term": "Delimitation", "meaning": "redrawing"}],
           "interview_question": "What is your opinion on delimitation?",
           "recall_questions": ["What is delimitation?", "Who loses seats?", "What next?"],
           "hidden": {"affected_areas": ["Parliament"], "stakeholders": [{"who": "South", "effect": "fewer seats", "direction": "lose"}],
                      "worries": ["federal tension"], "upsides": ["fair representation"], "second_order": [], "arguments_for": [],
                      "arguments_against": [], "what_to_watch": ["court challenge"]}}


def fake_chat(system, user, max_tokens=3000, temperature=0.3):
    if "news editor" in system:
        return {"stories": [{"slot": s, "title": f"Story {s}", "why": "", "article_ids": [0, 1]} for s in ("india", "world", "wildcard")]}
    if "editor of a current-affairs" in system:
        return DOSSIER
    if "Socratic" in system:
        return {"hint": "Think about infrastructure."}
    if "grade a reader's own analysis" in system:
        return {"breadth": 15, "depth": 10, "balance": 12, "evidence": 8, "gaps": [{"area": "x", "missing": "y"}],
                "strong_points": ["a"], "second_order_nudge": "n", "steelman_prompt": "s"}
    if "interviewer" in system:
        return {"question": "Who loses seats?"}
    if "examiner" in system:
        return {"structure": {"score": 12, "comment": ""}, "accuracy": {"score": 15, "comment": "", "errors": []},
                "coverage": {"score": 8, "comment": "", "missed": ["x"]}, "vocabulary": {"score": 6, "comment": "", "better_words": []},
                "argument": {"score": 6, "comment": ""}, "what_i_missed": ["x"], "next_time_focus": "f", "rewrite": "r"}
    if "recall answer" in system:
        return {"score": 7, "feedback": "ok", "key_points_missed": [], "model_answer": "m"}
    raise AssertionError("unexpected prompt: " + system[:60])


def fake_transcribe(audio, filename, content_type, prompt=""):
    words, t = [], 0.0
    for i in range(60):
        words.append({"word": "um" if i == 5 else f"word{i % 20}", "start": t, "end": t + 0.3})
        t += 0.45
    return {"text": " ".join(w["word"] for w in words), "words": words, "duration": t}


def setup_module(_):
    hl = [{"id": i, "source": "S%d" % (i % 3), "title": f"Headline {i}", "url": f"http://x/{i}", "summary": ""} for i in range(20)]
    news.fetch_headlines = lambda *a, **k: hl
    news.fetch_article_text = lambda url: "word " * 400
    for mod in (pipeline, main):
        mod.chat_json = fake_chat
    main.transcribe = fake_transcribe


def test_auth():
    assert client.get("/api/today").status_code == 401


def test_full_flow():
    pipeline.STATE["error"] = None
    r = client.get("/api/today", headers=H).json()  # triggers background build
    for _ in range(50):
        import time
        time.sleep(0.1)
        r = client.get("/api/today", headers=H).json()
        if len(r["stories"]) == 3 and not r["building"]:
            break
    assert len(r["stories"]) == 3, r
    sid = r["stories"][0]["id"]

    s = client.get(f"/api/stories/{sid}", headers=H).json()
    assert "hidden" not in s["dossier"] and s["dossier"]["what_happened"]

    h = client.post(f"/api/stories/{sid}/hint", headers=H, json={"field": "affected", "level": 2, "current_text": ""}).json()
    assert h["hint"]
    h4 = client.post(f"/api/stories/{sid}/hint", headers=H, json={"field": "stakeholders", "level": 4}).json()
    assert h4["reveal"]

    t = client.post(f"/api/stories/{sid}/think", headers=H, json={
        "answers": {"affected": "a", "stakeholders": "b", "worries": "c", "upsides": "d", "prediction": "court case"},
        "hints": {"affected": 2}}).json()
    assert t["raw"] == 45 and t["penalty"] == 4 and t["score"] == 41

    sess = client.post(f"/api/stories/{sid}/sessions", headers=H, json={}).json()
    assert sess["max_turns"] == 3
    audio = {"audio": ("a.webm", b"x" * 5000, "audio/webm")}
    t1 = client.post(f"/api/sessions/{sess['id']}/turns", headers=H, data={"idx": 0, "question": sess["question"]}, files=audio).json()
    assert t1["followup"] and not t1["done"] and t1["metrics"]["wpm"] > 0
    t2 = client.post(f"/api/sessions/{sess['id']}/turns", headers=H, data={"idx": 1, "question": t1["followup"]}, files=audio).json()
    t3 = client.post(f"/api/sessions/{sess['id']}/turns", headers=H, data={"idx": 2, "question": t2["followup"]}, files=audio).json()
    assert t3["done"]
    fin = client.post(f"/api/sessions/{sess['id']}/finish", headers=H).json()
    assert 0 < fin["result"]["total"] <= 100

    retry = client.post(f"/api/stories/{sid}/sessions", headers=H, json={"focus": "no fillers", "parent_id": sess["id"]}).json()
    assert retry["max_turns"] == 1

    p = client.get("/api/progress", headers=H).json()
    assert p["sessions"] and p["thinks"] and p["streak"] == 1

    # recall: force due today
    from server import db
    db.run("UPDATE recalls SET due_day=?", (db.today(),))
    r = client.get("/api/today", headers=H).json()
    assert r["recall_due"]
    g = client.post(f"/api/recalls/{r['recall_due']['id']}/answer", headers=H, json={"answer": "redrawing"}).json()
    assert g["score"] == 7
    db.run("UPDATE predictions SET check_after=?", (db.today(),))
    r = client.get("/api/today", headers=H).json()
    assert r["predictions_due"]
    assert client.post(f"/api/predictions/{r['predictions_due'][0]['id']}/resolve", headers=H, json={"outcome": "partly"}).status_code == 200


def test_too_short():
    r = client.post("/api/stories/1/sessions", headers=H, json={}).json()
    x = client.post(f"/api/sessions/{r['id']}/turns", headers=H, data={"idx": 0, "question": "q"}, files={"audio": ("a.webm", b"x", "audio/webm")})
    assert x.status_code == 422
```

## 4. CHECKS (run all, show real output)

```bash
# 1. unit + end-to-end tests with Groq mocked (must print: 7 passed)
python -m pytest -q

# 2. generate icons
python scripts/make_icons.py

# 3. (after the user fills .env) confirm model ids are valid on Groq
python scripts/check_models.py        # expect: LLM_MODEL=...: OK   and   WHISPER_MODEL=...: OK

# 4. start the server
./run.sh                               # Windows: python -m uvicorn server.main:app --host 0.0.0.0 --port 8000

# 5. in another terminal
curl http://localhost:8000/api/health  # expect {"ok":true,"version":"0.1.0",...}
curl -i http://localhost:8000/api/today   # expect HTTP 401 (no token)
curl -H "X-Token: <APP_TOKEN>" http://localhost:8000/api/today   # expect JSON with "building": true on first call

# 6. optional: pre-build today's stories without opening the app
python -m server.pipeline
```

If `check_models.py` prints `NOT FOUND`, edit **only** the matching line in `.env` to one of the ids it listed (for the LLM choose an `openai/gpt-oss-*` or `qwen/*` text model). Do not edit code.

## 5. MANUAL TEST SCRIPT (tell the user to do this on the laptop first)

1. Open `http://localhost:8000` → enter the token → Home appears.
2. Wait 1–3 minutes → three story cards appear. (If fewer than 3: Settings → **Fetch missing stories**.)
3. Open a story → read → **Now think →**.
4. Type one line in "What gets affected?" → press **Hint** three times (watch it escalate), then **Check my thinking**.
5. Press **Speak about it →** → **Start speaking** → talk 30+ seconds → **Stop** → **Send**. A transcript, wpm and follow-up question appear.
6. Answer the follow-up(s), or press **Skip, score me now** → result screen with score /100.
7. Press **Retry with this focus** → record again → result shows `(+N vs last try)`.
8. Open **Progress** and **Settings**; no errors.

## 6. PUTTING IT ON THE PHONE (HTTPS is required for the microphone)

Recommended (free, private): **Tailscale Serve**
1. Install Tailscale on the PC and on the phone; sign in to the same account.
2. On the PC, with the server running: `tailscale serve --bg 8000`
3. Tailscale prints an `https://<pc-name>.<tailnet>.ts.net` URL. Open it on the phone.
4. Chrome (Android): ⋮ → **Install app**. Safari (iPhone): Share → **Add to Home Screen**.
5. Enter the `APP_TOKEN` once.

Alternative (public URL, protected only by the token): `cloudflared tunnel --url http://localhost:8000`.

## 7. HOW THE USER UPDATES THE APP LATER

- Frontend change: edit files in `web/`, then refresh the app. (Service worker is network-first.)
- Backend change: edit files in `server/`, restart `./run.sh`.
- Prompt wording (how stories, hints, scoring behave): edit only `server/prompts.py`.
- News sources: edit only the `FEEDS` list in `server/news.py`.
- Model ids: edit only `.env`.
- Backup: copy `data/awaaz.db`.

## 8. KNOWN, INTENTIONAL BEHAVIOUR (not bugs — do not "fix")

- The first open of each day shows "Preparing stories…" for 1–3 minutes.
- Fewer than 3 stories can appear if articles are paywalled; the user can retry from Settings.
- The filler count can be low because Whisper removes "um/uh"; pauses are the more reliable signal. The result screen says so.
- `think` penalty is 2 points per hint step (level 1=1 step … level 4=4 steps), capped at 20.
- Recall questions appear only after the user finishes a **non-retry** speaking session for that story.
- No alarm, no camera, no accounts. These are out of scope for this build.

## 9. REPORT BACK

When finished, reply with exactly:
1. The directory tree.
2. The real output of `python -m pytest -q`.
3. The real output of `python scripts/check_models.py` (after the user filled `.env`).
4. The result of the `curl` health check.
5. Anything you had to change, and why. (Expected: nothing.)
