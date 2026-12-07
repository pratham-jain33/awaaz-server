"""All settings live here. Everything is read from environment / .env."""
import os
from pathlib import Path
from dotenv import load_dotenv

BASE = Path(__file__).resolve().parent.parent
load_dotenv(BASE / ".env")

APP_VERSION = "0.1.0"

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
APP_TOKEN = os.getenv("APP_TOKEN", "")            # v1 name, kept as the fallback
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN") or APP_TOKEN  # only admin/rebuild routes use this

# Model ids change often on Groq. Keep them in .env, never hard-code elsewhere.
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")
LLM_MODEL_CHEAP = os.getenv("LLM_MODEL_CHEAP", "openai/gpt-oss-20b")
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "whisper-large-v3-turbo")
WHISPER_LANGUAGE = os.getenv("WHISPER_LANGUAGE", "en")  # "" = auto-detect
REASONING_EFFORT = os.getenv("REASONING_EFFORT", "low")  # low|medium|high, "" = don't send

# Provider chain, tried in order. One credential per provider, never more.
LLM_PROVIDERS = [p.strip() for p in os.getenv("LLM_PROVIDERS", "groq").split(",") if p.strip()]
CLOUDFLARE_ACCOUNT_ID = os.getenv("CLOUDFLARE_ACCOUNT_ID", "")
CLOUDFLARE_API_KEY = os.getenv("CLOUDFLARE_API_KEY", "")
CLOUDFLARE_MODEL = os.getenv("CLOUDFLARE_MODEL", "@cf/meta/llama-3.1-8b-instruct")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")

USE_EMBEDDINGS = os.getenv("USE_EMBEDDINGS", "1") == "1"
EMBED_MODEL = os.getenv("EMBED_MODEL", "")

# Cost guardrails. Optional calls stop at the budget; think/finish always run.
DAILY_CALL_BUDGET = int(os.getenv("DAILY_CALL_BUDGET", "2000"))
DAILY_TOKEN_BUDGET = int(os.getenv("DAILY_TOKEN_BUDGET", "400000"))

# Ads. Rewarded only; there is no banner, interstitial or app-open ad in v1.
ADMOB_APP_ID = os.getenv("ADMOB_APP_ID", "")
ADMOB_REWARDED_UNIT_ID = os.getenv("ADMOB_REWARDED_UNIT_ID", "")
ADMOB_NATIVE_UNIT_ID = os.getenv("ADMOB_NATIVE_UNIT_ID", "")  # WP9 only, unused in v1
AD_FREE_HOURS = int(os.getenv("AD_FREE_HOURS", "24"))
REWARDED_TO_UNLOCK = int(os.getenv("REWARDED_TO_UNLOCK", "3"))
DAILY_REWARDED_CAP = int(os.getenv("DAILY_REWARDED_CAP", "3"))
# 1 = simulate a completed rewarded view locally so the flow is testable in a
# browser. Must be 0 in any shipped build; asserted at startup (see main.py).
DEV_ADS = os.getenv("DEV_ADS", "0") == "1"

APP_TZ = os.getenv("APP_TZ", "Asia/Kolkata")
DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE / "data")))
DB_PATH = DATA_DIR / "awaaz.db"
AUDIO_DIR = DATA_DIR / "audio"   # every uploaded answer is kept here, never discarded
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
