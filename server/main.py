"""FastAPI app: JSON API under /api, static PWA served from /web."""
import hmac
import re
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import ads_ssv, config, db, pipeline, prompts
from .groq_client import GroqError
from .llm_router import AllProvidersDown, BudgetExhausted, chat_json, transcribe, usage_today
from .metrics import compute_metrics

db.init()
app = FastAPI(title="Awaaz")

LLM_ERRORS = (GroqError, AllProvidersDown)

DEVICE_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def current_user(x_device: str = Header(default="")) -> str:
    """Every device is a user. An unknown or missing id gets a fresh account — never a 401."""
    uid = (x_device or "").strip()
    if not DEVICE_RE.match(uid):
        uid = "anon-" + uuid.uuid4().hex
    db.ensure_user(uid)
    return uid


def admin(x_token: str = Header(default="")):
    """Only for rebuild/usage routes. Uses ADMIN_TOKEN, falling back to the old APP_TOKEN."""
    if not config.ADMIN_TOKEN:
        raise HTTPException(503, "Admin routes are disabled: set ADMIN_TOKEN in .env.")
    if not hmac.compare_digest(x_token, config.ADMIN_TOKEN):
        raise HTTPException(401, "bad token")


api = APIRouter(prefix="/api")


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


def friendly_llm_error(e: Exception) -> str:
    """Turn a raw provider error into one sentence the reader can act on."""
    msg = str(e)
    low = msg.lower()
    if "no llm provider" in low or "no api key" in low or "no transcription provider" in low:
        return "No AI provider is configured. Check GROQ_API_KEY in .env, then try again."
    if "429" in msg or "rate limit" in low:
        return "The AI is rate-limited right now. Wait about a minute, then try again. Nothing you recorded is lost."
    if "401" in msg or "403" in msg or "api key" in low:
        return "The AI service rejected the API key. Check GROQ_API_KEY in .env, then try again."
    if "404" in msg or "model_not_found" in low:
        return "That model id no longer exists on Groq. Run scripts/check_models.py and update .env."
    if ("invalid json" in low or "bad json" in low
            or "failed to generate json" in low or "json_validate_failed" in low):
        return "The AI returned an answer that could not be read. Try again."
    return "The AI could not be reached. Try again. Nothing you recorded is lost."


def llm_or_502(*a, **kw) -> dict:
    try:
        return chat_json(*a, **kw)
    except LLM_ERRORS as e:
        print(f"[llm] {e}")
        raise HTTPException(502, friendly_llm_error(e))


# ---------------------------------------------------------------- health / ingest / today
@app.get("/api/health")
def health():
    return {"ok": True, "version": config.APP_VERSION, "llm": config.LLM_MODEL, "whisper": config.WHISPER_MODEL,
            # Public ad settings only: whether ads are simulated, and the rewarded
            # unit id the native SDK needs. No keys, no budgets.
            "dev_ads": config.DEV_ADS,
            "admob_rewarded": config.ADMOB_REWARDED_UNIT_ID}


@api.post("/ingest")
def ingest(_: None = Depends(admin)):
    return {"started": pipeline.start_background(auto=False)}


def streak(user: str) -> int:
    days = {r["day"] for r in db.rows(
        "SELECT DISTINCT day FROM sessions WHERE user_id=? AND finished_at IS NOT NULL", (user,))}
    d = db.today()
    if d not in days:
        d = db.add_days(d, -1)
    n = 0
    while d in days:
        n += 1
        d = db.add_days(d, -1)
    return n


@api.post("/admin/build")
def admin_build(_: None = Depends(admin)):
    """Manual recovery only. The normal path is the 05:30 cron job."""
    return {"started": pipeline.start_background(auto=False)}


@api.get("/admin/usage")
def admin_usage(_: None = Depends(admin)):
    return usage_today()


# ---------------------------------------------------------------- ads (rewarded only)
# Three placements exist and no others: retry, extra_story, rapid_fire.
# There is no banner, no interstitial and no app-open ad anywhere in v1.
PLACEMENTS = ("retry", "extra_story", "rapid_fire")


class AdCompleteIn(BaseModel):
    placement: Literal["retry", "extra_story", "rapid_fire"]
    format: Literal["rewarded"] = "rewarded"


@api.get("/ads/state")
def ads_state(user: str = Depends(current_user)):
    return db.ad_state(user)


@api.get("/ads/ssv")
def ads_ssv_callback(request: Request):
    """AdMob's rewarded server-side verification callback.

    AdMob never sends X-Device; the identity arrives as the `user_id` we set on
    the ad request (or in `custom_data` as a fallback). The signature is checked
    against Google's published keys, so this is the only route that may move the
    ad-free counter in a shipped build.
    """
    params = dict(request.query_params)
    raw = request.scope.get("query_string", b"").decode("latin-1")
    if not ads_ssv.verify(raw, params.get("key_id", ""), params.get("signature", "")):
        return PlainTextResponse("signature verification failed", status_code=403)
    if not ads_ssv.fresh(params):
        return PlainTextResponse("stale callback", status_code=400)

    unit = params.get("ad_unit", "")
    if config.ADMOB_REWARDED_UNIT_ID and unit and unit != config.ADMOB_REWARDED_UNIT_ID:
        return PlainTextResponse("unexpected ad unit", status_code=400)

    placement = params.get("custom_data") or params.get("placement") or "retry"
    if placement not in PLACEMENTS:
        placement = "retry"   # never reject a paid view over a label
    uid = params.get("user_id") or ""
    if not DEVICE_RE.match(uid or ""):
        return PlainTextResponse("no user id", status_code=400)

    db.record_ad_event(uid, placement, "rewarded", True, txn=params.get("transaction_id"))
    return PlainTextResponse("ok")


@api.post("/ads/complete")
def ads_complete(body: AdCompleteIn, user: str = Depends(current_user)):
    """Local simulation, DEV_ADS only.

    This is the endpoint a forged client would call. With DEV_ADS=0 it refuses,
    which is what makes the ad-free bank trustworthy in a shipped build."""
    if not config.DEV_ADS:
        raise HTTPException(403, "Client-reported ad completion is not accepted.")
    return db.record_ad_event(user, body.placement, body.format, True)


@api.get("/archive")
def archive(user: str = Depends(current_user)):
    """One past dossier the `extra_story` placement can reveal.

    Re-reading costs no inference, which is why this is the fourth story: the
    reward is extra practice, not extra spend. Unread dossiers win; if there are
    none, the most recent one still stands."""
    return db.row("""SELECT s.id, s.day, s.slot, s.title FROM stories s
                     LEFT JOIN story_progress p ON p.story_id=s.id AND p.user_id=?
                     WHERE s.day < ?
                     ORDER BY (p.read_at IS NULL) DESC, s.day DESC, s.id DESC LIMIT 1""",
                  (user, db.today())) or {}


# ---------------------------------------------------------------- mailing list
class PayInterestIn(BaseModel):
    email: str = ""
    note: str = ""


@api.post("/pay-interest")
def pay_interest(body: PayInterestIn):
    """A mailing list, nothing more. No payment code lives in this repo.

    The response is identical whether the address is new or already known, so
    the endpoint cannot be used to test who is on the list."""
    email = (body.email or "").strip()
    if "@" not in email or not (5 <= len(email) <= 120):
        raise HTTPException(422, "That does not look like an email address.")
    note = (body.note or "").strip()[:500]
    db.add_pay_interest(email, note)
    return {"ok": True}


@api.get("/today")
def today(user: str = Depends(current_user)):
    day = db.today()
    stories = db.rows("""SELECT s.id, s.slot, s.title, s.tag, p.read_at, p.think_score, p.speak_score
                         FROM stories s LEFT JOIN story_progress p ON p.story_id=s.id AND p.user_id=?
                         WHERE s.day=? ORDER BY s.id""", (user, day))
    # The dossiers are built once a day by cron, never by a reader's request.
    error = pipeline.STATE["error"] or (None if stories else "Today's stories are not ready yet.")
    recall = db.row("""SELECT r.id, r.question, s.title FROM recalls r JOIN stories s ON s.id=r.story_id
                       WHERE r.user_id=? AND r.done_at IS NULL AND r.due_day<=? ORDER BY r.due_day LIMIT 1""",
                    (user, day))
    preds = db.rows("""SELECT p.id, p.text, s.title FROM predictions p JOIN stories s ON s.id=p.story_id
                       WHERE p.user_id=? AND p.outcome IS NULL AND p.check_after<=? ORDER BY p.check_after LIMIT 3""",
                    (user, day))
    return {
        "day": day,
        "stories": stories,
        "building": pipeline.STATE["running"],
        "progress": pipeline.STATE["progress"],
        "error": error,
        "recall_due": recall,
        "predictions_due": preds,
        "streak": streak(user),
        "ad_state": db.ad_state(user),
    }


# ---------------------------------------------------------------- story / think
@api.get("/stories/{story_id}")
def story(story_id: int, user: str = Depends(current_user)):
    s = get_story(story_id)
    p = db.progress_of(user, story_id)
    last = db.row("SELECT id FROM sessions WHERE story_id=? AND user_id=? AND finished_at IS NOT NULL "
                  "ORDER BY id DESC LIMIT 1", (story_id, user))
    return {"id": s["id"], "slot": s["slot"], "day": s["day"], "title": s["title"],
            "read_at": p.get("read_at"), "think_score": p.get("think_score"), "speak_score": p.get("speak_score"),
            "last_session": last["id"] if last else None,
            "dossier": public_dossier(s["dossier"]), "sources": s["sources"]}


@api.post("/stories/{story_id}/read")
def mark_read(story_id: int, user: str = Depends(current_user)):
    get_story(story_id)
    db.set_progress(user, story_id, read_at=db.now_utc())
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
def hint(story_id: int, body: HintIn, user: str = Depends(current_user)):
    s = get_story(story_id)
    ref = _fmt_ref(s["dossier"]["hidden"].get(FIELD_KEYS[body.field], []))
    if body.level == 4:
        return {"level": 4, "reveal": ref}
    # Levels 1-3 were generated once at build time: this is a database read, not an LLM call.
    cached = db.row("SELECT hint FROM story_hints WHERE story_id=? AND field=? AND level=?",
                    (story_id, body.field, body.level))
    if cached:
        return {"level": body.level, "hint": cached["hint"]}
    # Fallback for stories built before hints existed, or where generation failed.
    prompt_user = (f"STORY: {s['title']}\nFACTS: {' | '.join(s['dossier']['what_happened'])}\n"
                   f"DIMENSION: {body.field}\nLEVEL: {body.level}\nREFERENCE (hidden): {ref}\n"
                   f"READER HAS WRITTEN SO FAR: {body.current_text or '(nothing yet)'}")
    try:
        d = chat_json(prompts.HINT_SYSTEM, prompt_user, max_tokens=300, temperature=0.4, optional=True)
    except BudgetExhausted:
        return {"level": 4, "reveal": ref}  # budget spent: fall through to the raw reference
    except LLM_ERRORS as e:
        print(f"[llm] {e}")
        raise HTTPException(502, friendly_llm_error(e))
    return {"level": body.level, "hint": str(d.get("hint", "Think about who is directly affected."))}


class ThinkIn(BaseModel):
    answers: dict[str, str]
    hints: dict[str, int] = {}


@api.post("/stories/{story_id}/think")
def think(story_id: int, body: ThinkIn, user: str = Depends(current_user)):
    s = get_story(story_id)
    answers = {k: (body.answers.get(k) or "").strip() for k in FIELD_KEYS}
    prompt_user = (f"STORY: {s['title']}\nFACTS:\n- " + "\n- ".join(s["dossier"]["what_happened"]) +
                   f"\n\nREFERENCE ANALYSIS (hidden from reader): {db.j(s['dossier']['hidden'])}\n\n"
                   "READER'S ANSWERS:\n" + "\n".join(f"[{k}] {v or '(blank)'}" for k, v in answers.items()))
    d = llm_or_502(prompts.THINK_SYSTEM, prompt_user, max_tokens=1200, temperature=0.2)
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
    db.run("INSERT INTO think_attempts(story_id,answers,hints,hints_used,result,score,day,created_at,user_id) "
           "VALUES(?,?,?,?,?,?,?,?,?)",
           (story_id, db.j(answers), db.j(body.hints), hints_used, db.j(result), score, day, db.now_utc(), user))
    db.set_progress(user, story_id, think_score=score, read_at=db.now_utc())
    pred = answers.get("prediction", "")
    if pred and not db.row("SELECT id FROM predictions WHERE story_id=? AND text=? AND user_id=?", (story_id, pred, user)):
        db.run("INSERT INTO predictions(story_id,text,check_after,created_at,user_id) VALUES(?,?,?,?,?)",
               (story_id, pred, db.add_days(day, config.PREDICTION_DAYS), db.now_utc(), user))
    return result


@api.get("/stories/{story_id}/think")
def think_latest(story_id: int, user: str = Depends(current_user)):
    a = db.row("SELECT result FROM think_attempts WHERE story_id=? AND user_id=? ORDER BY id DESC LIMIT 1",
               (story_id, user))
    return {"result": db.unj(a["result"]) if a else None}


# ---------------------------------------------------------------- speaking sessions
class SessionIn(BaseModel):
    focus: str = ""
    parent_id: Optional[int] = None


@api.post("/stories/{story_id}/sessions")
def new_session(story_id: int, body: SessionIn, user: str = Depends(current_user)):
    s = get_story(story_id)
    if body.parent_id and not db.row("SELECT id FROM sessions WHERE id=? AND user_id=?", (body.parent_id, user)):
        raise HTTPException(404, "session not found")
    max_turns = config.MAX_TURNS_RETRY if body.focus else config.MAX_TURNS
    sid = db.run("INSERT INTO sessions(story_id,parent_id,focus,max_turns,day,created_at,user_id) "
                 "VALUES(?,?,?,?,?,?,?)",
                 (story_id, body.parent_id, body.focus, max_turns, db.today(), db.now_utc(), user))
    return {"id": sid, "question": s["dossier"]["interview_question"], "max_turns": max_turns,
            "focus": body.focus, "title": s["title"]}


def get_session(sid: int, user: str) -> dict:
    sess = db.row("SELECT * FROM sessions WHERE id=? AND user_id=?", (sid, user))
    if not sess:
        raise HTTPException(404, "session not found")
    return sess


AUDIO_TYPES = {"webm": "audio/webm", "m4a": "audio/mp4", "mp4": "audio/mp4",
               "ogg": "audio/ogg", "wav": "audio/wav", "mp3": "audio/mpeg"}


def audio_path(sid: int, idx: int):
    """The saved recording for one answer, if there is one."""
    for p in sorted(config.AUDIO_DIR.glob(f"{sid}-{idx}.*")):
        return p
    return None


@api.post("/sessions/{sid}/turns")
def add_turn(sid: int, idx: int = Form(...), question: str = Form(...), audio: UploadFile = File(...),
             user: str = Depends(current_user)):
    sess = get_session(sid, user)
    if sess["finished_at"]:
        raise HTTPException(400, "session already finished")
    s = get_story(sess["story_id"])
    data = audio.file.read()
    if len(data) < 2000:
        raise HTTPException(422, "too_short")

    # Keep the recording on disk first: transcription or grading may fail, the audio must not.
    ext = (audio.filename or "audio.webm").rsplit(".", 1)[-1].lower()
    if ext not in AUDIO_TYPES:
        ext = "webm"
    config.AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    (config.AUDIO_DIR / f"{sid}-{idx}.{ext}").write_bytes(data)

    try:
        tr = transcribe(data, audio.filename or "audio.webm", audio.content_type or "audio/webm",
                        prompt=f"Umm, uh, so, like, you know, I mean, basically... {s['title']}.")
    except LLM_ERRORS as e:
        raise HTTPException(502, friendly_llm_error(e))
    if len(tr["words"]) < 8 and len(tr["text"].split()) < 8:
        raise HTTPException(422, "too_short")

    db.run("DELETE FROM turns WHERE session_id=? AND idx>=?", (sid, idx))  # allows redo
    m = compute_metrics([tr["words"]])
    turn_id = db.run("INSERT INTO turns(session_id,idx,question,transcript,words,metrics,created_at) VALUES(?,?,?,?,?,?,?)",
                     (sid, idx, question, tr["text"], db.j(tr["words"]), db.j(m), db.now_utc()))

    followup = None
    if idx + 1 < sess["max_turns"]:
        fu_prompt = (f"STORY: {s['title']}\nFACTS: {' | '.join(s['dossier']['what_happened'])}\n"
                     f"REFERENCE: {db.j(s['dossier']['hidden'])}\nQUESTION JUST ASKED: {question}\nCANDIDATE SAID: {tr['text']}")
        try:
            followup = str(chat_json(prompts.FOLLOWUP_SYSTEM, fu_prompt, max_tokens=250,
                                     temperature=0.5, optional=True).get("question", ""))
        except (GroqError, AllProvidersDown, BudgetExhausted):
            pass
        followup = followup or "Can you give me a concrete example, and tell me who is affected most?"
    return {"turn_id": turn_id, "transcript": tr["text"],
            "metrics": {k: m[k] for k in ("wpm", "pauses", "filler_hard", "filler_soft", "fluency", "words")},
            "followup": followup, "done": followup is None}


@api.post("/sessions/{sid}/finish")
def finish(sid: int, user: str = Depends(current_user)):
    sess = get_session(sid, user)
    if sess["finished_at"]:
        return session_view(sid, user)
    s = get_story(sess["story_id"])
    turns = db.rows("SELECT * FROM turns WHERE session_id=? ORDER BY idx", (sid,))
    if not turns:
        raise HTTPException(400, "No answers were recorded for this session. Record one, then score it.")
    metrics = compute_metrics([db.unj(t["words"], []) for t in turns])
    qa = "\n\n".join(f"INTERVIEWER: {t['question']}\nCANDIDATE: {t['transcript']}" for t in turns)
    focus = f"\nThe candidate was trying to improve ONE thing this time: {sess['focus']}. Comment on it in next_time_focus." if sess["focus"] else ""
    judge_prompt = (f"DOSSIER FACTS: {db.j(public_dossier(s['dossier']))}\nREFERENCE ANALYSIS: {db.j(s['dossier']['hidden'])}\n\n"
                    f"TRANSCRIPT:\n{qa}{focus}\n\nTarget length of a good answer: about 90-120 seconds per question. "
                    f"Delivery stats for context (do not grade them): {metrics['wpm']} wpm, {metrics['words']} words.")
    try:
        j = chat_json(prompts.JUDGE_SYSTEM, judge_prompt, max_tokens=3000, temperature=0.2)
    except LLM_ERRORS as e:
        # Grading is the only step that can fail here. Keep the delivery report, keep the session
        # open, and let the reader press Retry instead of losing the attempt.
        print(f"[judge] {e}")
        pending = {
            "pending": True, "total": None, "fluency_points": round(metrics["fluency"] * 0.25),
            "fluency_max": 25, "parts": None, "metrics": metrics, "what_i_missed": [],
            "next_time_focus": "", "rewrite": "", "error": friendly_llm_error(e),
        }
        db.run("UPDATE sessions SET score_json=?, fluency=? WHERE id=?", (db.j(pending), metrics["fluency"], sid))
        return session_view(sid, user)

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
    db.set_progress(user, s["id"], speak_score=total)
    if not sess["focus"] and not db.row("SELECT id FROM recalls WHERE story_id=? AND user_id=?", (s["id"], user)):
        qs = s["dossier"]["recall_questions"]
        for i, days in enumerate(config.RECALL_INTERVALS):
            db.run("INSERT INTO recalls(story_id,due_day,interval_days,question,user_id) VALUES(?,?,?,?,?)",
                   (s["id"], db.add_days(db.today(), days), days, qs[i % len(qs)], user))
    return session_view(sid, user)


@api.get("/sessions/{sid}")
def session_view(sid: int, user: str = Depends(current_user)):
    sess = get_session(sid, user)
    s = get_story(sess["story_id"])
    turns = db.rows("SELECT idx,question,transcript,metrics FROM turns WHERE session_id=? ORDER BY idx", (sid,))
    for t in turns:
        t["metrics"] = db.unj(t["metrics"], {})
        t["has_audio"] = audio_path(sid, t["idx"]) is not None
    parent_total = None
    if sess["parent_id"]:
        p = db.row("SELECT total FROM sessions WHERE id=? AND user_id=?", (sess["parent_id"], user))
        parent_total = p["total"] if p else None
    return {"id": sid, "story_id": s["id"], "title": s["title"], "focus": sess["focus"],
            "max_turns": sess["max_turns"], "finished": bool(sess["finished_at"]), "turns": turns,
            "result": db.unj(sess["score_json"]), "parent_total": parent_total,
            "question": s["dossier"]["interview_question"]}


@api.get("/sessions/{sid}/turns/{idx}/audio")
def turn_audio(sid: int, idx: int, user: str = Depends(current_user)):
    get_session(sid, user)
    p = audio_path(sid, idx)
    if not p:
        raise HTTPException(404, "No recording was saved for this answer.")
    return FileResponse(p, media_type=AUDIO_TYPES.get(p.suffix.lstrip(".").lower(), "application/octet-stream"))


# ---------------------------------------------------------------- predictions / recall / progress
class ResolveIn(BaseModel):
    outcome: Literal["happened", "partly", "no"]
    note: str = ""


@api.post("/predictions/{pid}/resolve")
def resolve_prediction(pid: int, body: ResolveIn, user: str = Depends(current_user)):
    db.run("UPDATE predictions SET outcome=?, note=? WHERE id=? AND user_id=?", (body.outcome, body.note, pid, user))
    return {"ok": True}


@api.get("/recalls/{rid}")
def recall_get(rid: int, user: str = Depends(current_user)):
    r = db.row("SELECT r.*, s.title FROM recalls r JOIN stories s ON s.id=r.story_id WHERE r.id=? AND r.user_id=?",
               (rid, user))
    if not r:
        raise HTTPException(404, "recall not found")
    return {"id": r["id"], "title": r["title"], "question": r["question"], "done": bool(r["done_at"]),
            "grade": db.unj(r["grade"]), "answer": r["answer"]}


class RecallIn(BaseModel):
    answer: str


@api.post("/recalls/{rid}/answer")
def recall_answer(rid: int, body: RecallIn, user: str = Depends(current_user)):
    r = db.row("SELECT * FROM recalls WHERE id=? AND user_id=?", (rid, user))
    if not r:
        raise HTTPException(404, "recall not found")
    s = get_story(r["story_id"])
    recall_prompt = (f"DOSSIER: {db.j(public_dossier(s['dossier']))}\nREFERENCE: {db.j(s['dossier']['hidden'])}\n"
                     f"QUESTION: {r['question']}\nREADER ANSWER: {body.answer or '(blank)'}")
    d = llm_or_502(prompts.RECALL_SYSTEM, recall_prompt, max_tokens=600, temperature=0.2)
    grade = {"score": clamp(d.get("score", 0), 0, 10), "feedback": str(d.get("feedback", "")),
             "key_points_missed": [str(x) for x in d.get("key_points_missed", [])][:3],
             "model_answer": str(d.get("model_answer", ""))}
    db.run("UPDATE recalls SET answer=?, grade=?, done_at=? WHERE id=?", (body.answer, db.j(grade), db.now_utc(), rid))
    return grade


@api.get("/progress")
def progress(user: str = Depends(current_user)):
    # Every attempt that has something to show: graded ones, plus ones still waiting to be scored.
    sess = db.rows("SELECT id,story_id,day,total,fluency,focus,score_json FROM sessions "
                   "WHERE user_id=? AND (finished_at IS NOT NULL OR score_json IS NOT NULL) ORDER BY id DESC LIMIT 30",
                   (user,))
    for x in sess:
        r = db.unj(x.pop("score_json"), {}) or {}
        m = r.get("metrics", {})
        x["wpm"], x["fillers_per_100"], x["words"] = m.get("wpm"), m.get("fillers_per_100"), m.get("words")
        x["pending"] = bool(r.get("pending"))
    thinks = db.rows("SELECT story_id,day,score,hints_used FROM think_attempts WHERE user_id=? ORDER BY id DESC LIMIT 30",
                     (user,))
    pred = db.rows("SELECT outcome, COUNT(*) n FROM predictions WHERE user_id=? AND outcome IS NOT NULL GROUP BY outcome",
                   (user,))
    recs = [db.unj(r["grade"], {}).get("score")
            for r in db.rows("SELECT grade FROM recalls WHERE user_id=? AND grade IS NOT NULL", (user,))]
    recs = [x for x in recs if x is not None]
    return {"sessions": sess, "thinks": thinks, "predictions": {p["outcome"]: p["n"] for p in pred},
            "recall_avg": round(sum(recs) / len(recs), 1) if recs else None, "recall_n": len(recs),
            "streak": streak(user)}


# ---------------------------------------------------------------- app wiring
app.include_router(api)

# Google's official test ids (spec §11.4). Shipping with these earns nothing.
GOOGLE_TEST_PUB = "3940256099942544"


def _startup_checks():
    """Loud, non-fatal warnings about ad configuration. Never blocks serving."""
    if config.DEV_ADS:
        print("[awaaz] WARNING: DEV_ADS=1 - rewarded ads are simulated locally. "
              "Set DEV_ADS=0 in any build you ship.")
    if config.DEV_ADS:
        return
    for name in ("ADMOB_APP_ID", "ADMOB_REWARDED_UNIT_ID"):
        val = getattr(config, name, "") or ""
        if GOOGLE_TEST_PUB in val:
            print(f"[awaaz] WARNING: {name} is a Google TEST id ({val}). "
                  "Real ads will not serve and revenue is zero.")


_startup_checks()


@app.middleware("http")
async def no_cache(request, call_next):
    resp = await call_next(request)
    if not request.url.path.startswith("/api"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


app.mount("/", StaticFiles(directory=str(config.WEB_DIR), html=True), name="web")
