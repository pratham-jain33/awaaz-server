"""SQLite helpers. One short-lived connection per call; WAL mode."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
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
  created_at TEXT NOT NULL,
  txn TEXT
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
"""

# Tables that gained a per-user column in v2.
USER_TABLES = ("think_attempts", "sessions", "predictions", "recalls")


def _columns(c, table: str) -> set:
    return {r[1] for r in c.execute(f"PRAGMA table_info({table})").fetchall()}


def migrate():
    """Idempotent v2 migration: per-user columns, backfill, and a one-time copy of
    the old global story scores into story_progress under the 'legacy' user."""
    with conn() as c:
        for t in USER_TABLES:
            if "user_id" not in _columns(c, t):
                c.execute(f"ALTER TABLE {t} ADD COLUMN user_id TEXT")
        for t in USER_TABLES:
            c.execute(f"UPDATE {t} SET user_id='legacy' WHERE user_id IS NULL")
        # stories.* stay in place but are no longer read; hand their values to 'legacy'.
        for r in c.execute("SELECT id, read_at, think_score, speak_score FROM stories "
                           "WHERE read_at IS NOT NULL OR think_score IS NOT NULL OR speak_score IS NOT NULL").fetchall():
            c.execute("INSERT OR IGNORE INTO story_progress(user_id,story_id,read_at,think_score,speak_score) "
                      "VALUES('legacy',?,?,?,?)", (r["id"], r["read_at"], r["think_score"], r["speak_score"]))
        # AdMob's transaction id, so a replayed SSV callback cannot farm ad-free days.
        if "txn" not in _columns(c, "ad_events"):
            c.execute("ALTER TABLE ad_events ADD COLUMN txn TEXT")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_ad_events_txn ON ad_events(txn)")



def init():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with conn() as c:
        c.executescript(SCHEMA)
    migrate()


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


# ---------------------------------------------------------------- per-user helpers
def ensure_user(user_id: str):
    """Every device id is a valid user; the first request creates the row."""
    run("INSERT OR IGNORE INTO users(id, created_at) VALUES(?,?)", (user_id, now_utc()))


def set_progress(user_id: str, story_id: int, read_at=None, think_score=None, speak_score=None):
    """Upsert this user's progress for one story. read_at never moves once set."""
    run("INSERT OR IGNORE INTO story_progress(user_id,story_id) VALUES(?,?)", (user_id, story_id))
    if read_at is not None:
        run("UPDATE story_progress SET read_at=COALESCE(read_at,?) WHERE user_id=? AND story_id=?",
            (read_at, user_id, story_id))
    if think_score is not None:
        run("UPDATE story_progress SET think_score=? WHERE user_id=? AND story_id=?",
            (think_score, user_id, story_id))
    if speak_score is not None:
        run("UPDATE story_progress SET speak_score=? WHERE user_id=? AND story_id=?",
            (speak_score, user_id, story_id))


def progress_of(user_id: str, story_id: int) -> dict:
    return row("SELECT read_at, think_score, speak_score FROM story_progress WHERE user_id=? AND story_id=?",
               (user_id, story_id)) or {}


# ---------------------------------------------------------------- ads
def ad_state(user_id: str) -> dict:
    """Everything the client needs to decide whether to show a rewarded ad."""
    ensure_user(user_id)
    u = row("SELECT ad_free_until, rewarded_today, rewarded_day FROM users WHERE id=?", (user_id,)) or {}
    day = today()
    used = u.get("rewarded_today") or 0
    if (u.get("rewarded_day") or "") != day:
        used = 0  # the counter is per calendar day, not a rolling total
    until = u.get("ad_free_until")
    if until and until <= now_utc():
        until = None  # expired windows are reported as absent
    cap = config.DAILY_REWARDED_CAP
    return {
        "ad_free_until": until,
        "rewarded_today": used,
        "rewarded_cap": cap,
        "rewarded_to_unlock": config.REWARDED_TO_UNLOCK,
        "ad_free_hours": config.AD_FREE_HOURS,
        "placements_enabled": not until and used < cap,
    }


def record_ad_event(user_id: str, placement: str, fmt: str, completed: bool, txn: str | None = None) -> dict:
    """Log one rewarded event and, if it completed, advance the ad-free bank.

    `txn` is AdMob's transaction id. A duplicate txn is ignored, so a replayed
    SSV callback cannot hand out a second ad-free day."""
    ensure_user(user_id)
    day = today()
    try:
        run("INSERT INTO ad_events(user_id,placement,format,completed,day,created_at,txn) "
            "VALUES(?,?,?,?,?,?,?)",
            (user_id, placement, fmt, 1 if completed else 0, day, now_utc(), txn))
    except sqlite3.IntegrityError:
        if txn:
            return ad_state(user_id)  # already counted this transaction
        raise
    if not completed:
        return ad_state(user_id)

    u = row("SELECT rewarded_today, rewarded_day, ad_free_until FROM users WHERE id=?", (user_id,)) or {}
    used = u.get("rewarded_today") or 0
    if (u.get("rewarded_day") or "") != day:
        used = 0  # new day, new bank
    used += 1
    until = u.get("ad_free_until")
    if used >= config.REWARDED_TO_UNLOCK and not (until and until > now_utc()):
        until = (datetime.now(timezone.utc) + timedelta(hours=config.AD_FREE_HOURS)).isoformat(timespec="seconds")
    run("UPDATE users SET rewarded_today=?, rewarded_day=?, ad_free_until=? WHERE id=?",
        (used, day, until, user_id))
    return ad_state(user_id)


# ---------------------------------------------------------------- pay interest
def add_pay_interest(email: str, note: str = "") -> bool:
    """Insert an email once. Returns True if it was new, False if already known.
    The caller must never expose which of the two happened."""
    e = email.strip().lower()
    try:
        run("INSERT INTO pay_interest(email,note,created_at) VALUES(?,?,?)", (e, note, now_utc()))
        return True
    except Exception:
        return False
