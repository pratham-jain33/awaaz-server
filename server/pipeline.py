"""Daily pipeline: headlines -> LLM picks stories -> download articles -> LLM writes dossier -> save.
Runs in a background thread, started lazily the first time the app is opened each day."""
import threading
import traceback

from . import config, db, news, prompts
from .llm_router import chat_json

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


# ---------------------------------------------------------------- hint ladder
HINT_FIELDS = ("affected", "stakeholders", "worries", "upsides", "prediction")
REF_KEYS = {"affected": "affected_areas", "stakeholders": "stakeholders", "worries": "worries",
            "upsides": "upsides", "prediction": "what_to_watch"}


def _ref_items(hidden: dict, field: str) -> list[str]:
    out = []
    for x in hidden.get(REF_KEYS[field], []) or []:
        if isinstance(x, dict):
            out.append(f"{x.get('who', '')}: {x.get('effect', '')} ({x.get('direction', '')})")
        else:
            out.append(str(x))
    return [x for x in out if x.strip()]


def _ask_hints(d: dict, fields) -> dict:
    """One batched call for the given fields. Returns {(field, level): text}."""
    hidden = d["hidden"]
    part = "\n".join(f"[{f}] " + " | ".join(_ref_items(hidden, f)) for f in fields)
    user = (f"STORY: {d['title']}\nFACTS: {' | '.join(d['what_happened'])}\n\n"
            f"REFERENCE ANALYSIS:\n{part}\n\nDIMENSIONS TO WRITE: {', '.join(fields)}")
    data = chat_json(prompts.HINTS_BATCH_SYSTEM, user, max_tokens=1600, temperature=0.4)
    out = {}
    for f in fields:
        got = data.get(f) if isinstance(data.get(f), dict) else {}
        for lvl in (1, 2, 3):
            txt = str(got.get(str(lvl)) or "").strip()
            if txt:
                out[(f, lvl)] = txt
    return out


def make_hints(d: dict) -> dict:
    """All 15 hints for one story in two batched calls (3 fields + 2 fields),
    with a single top-up call for anything the model skipped."""
    out = _ask_hints(d, ["affected", "stakeholders", "worries"])
    out.update(_ask_hints(d, ["upsides", "prediction"]))
    missing = [f for f in HINT_FIELDS if any((f, lvl) not in out for lvl in (1, 2, 3))]
    if missing:
        out.update(_ask_hints(d, missing))
    return out


def save_hints(story_id: int, hints: dict):
    for (field, level), text in hints.items():
        db.run("INSERT OR REPLACE INTO story_hints(story_id,field,level,hint) VALUES(?,?,?,?)",
               (story_id, field, level, text))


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
        sid = db.run("INSERT INTO stories(day,slot,title,tag,dossier,sources,created_at) VALUES(?,?,?,?,?,?,?)",
                     (day, p["slot"], d["title"], d["tag"], db.j(d), db.j(sources), db.now_utc()))
        # Hints are paid for once, here, and then read from the database by every user.
        try:
            STATE["progress"] = f"Writing hints: {d['title'][:50]}"
            save_hints(sid, make_hints(d))
        except Exception as e:
            print(f"[hints] skipped for story {sid}: {e}")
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
