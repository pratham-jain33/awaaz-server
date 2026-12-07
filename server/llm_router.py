"""Provider chain, usage accounting and budget guardrails.

One credential per provider, read from .env. If more than one key is configured for
a provider the app refuses to start: quota exhaustion is never solved by rotating keys.
"""
import os

from . import config, db
from .groq_client import GroqError, chat_json as _chat, transcribe as _transcribe


class AllProvidersDown(Exception):
    """Every configured provider failed. main.py turns this into the friendly error."""


class BudgetExhausted(Exception):
    """A daily budget was hit and this particular call was optional."""


def _key_env_names(provider: str) -> list:
    prefix = provider.upper() + "_API_KEY"
    return [k for k in os.environ
            if k == prefix or (k.startswith(prefix + "_") and k[len(prefix) + 1:].isdigit())]


def assert_single_key():
    """Fail fast rather than silently cycling keys."""
    for name in config.LLM_PROVIDERS:
        found = [k for k in _key_env_names(name) if (os.environ.get(k) or "").strip()]
        if len(found) > 1:
            raise RuntimeError(
                f"{name}: {len(found)} API keys are configured ({', '.join(sorted(found))}). "
                "Exactly one key per provider is allowed; key rotation is forbidden by design.")


assert_single_key()


def _provider(name: str):
    if name == "groq":
        if not config.GROQ_API_KEY:
            return None
        return {"name": "groq", "base": config.GROQ_BASE, "key": config.GROQ_API_KEY,
                "model": config.LLM_MODEL, "cheap": config.LLM_MODEL_CHEAP}
    if name == "cloudflare":
        if not (config.CLOUDFLARE_API_KEY and config.CLOUDFLARE_ACCOUNT_ID):
            return None
        return {"name": "cloudflare",
                "base": f"https://api.cloudflare.com/client/v4/accounts/{config.CLOUDFLARE_ACCOUNT_ID}/ai/v1",
                "key": config.CLOUDFLARE_API_KEY,
                "model": config.CLOUDFLARE_MODEL, "cheap": config.CLOUDFLARE_MODEL}
    if name == "gemini":
        if not config.GEMINI_API_KEY:
            return None
        return {"name": "gemini", "base": "https://generativelanguage.googleapis.com/v1beta/openai",
                "key": config.GEMINI_API_KEY,
                "model": config.GEMINI_MODEL, "cheap": config.GEMINI_MODEL}
    print(f"[llm] unknown provider in LLM_PROVIDERS: {name}")
    return None


def chain() -> list:
    return [p for p in (_provider(n) for n in config.LLM_PROVIDERS) if p]


# ---------------------------------------------------------------- usage accounting
def record(provider: str, tokens_in: int = 0, tokens_out: int = 0):
    db.run("""INSERT INTO usage_daily(day,provider,calls,tokens_in,tokens_out) VALUES(?,?,1,?,?)
              ON CONFLICT(day,provider) DO UPDATE SET
                calls=calls+1,
                tokens_in=tokens_in+excluded.tokens_in,
                tokens_out=tokens_out+excluded.tokens_out""",
           (db.today(), provider, int(tokens_in), int(tokens_out)))
    _maybe_warn()


def usage_today() -> dict:
    rows = db.rows("SELECT provider, calls, tokens_in, tokens_out FROM usage_daily WHERE day=? ORDER BY provider",
                   (db.today(),))
    calls = sum(r["calls"] for r in rows)
    tokens = sum(r["tokens_in"] + r["tokens_out"] for r in rows)
    return {"day": db.today(), "providers": rows, "calls": calls, "tokens": tokens,
            "call_budget": config.DAILY_CALL_BUDGET, "token_budget": config.DAILY_TOKEN_BUDGET,
            "call_pct": round(100 * calls / config.DAILY_CALL_BUDGET, 1) if config.DAILY_CALL_BUDGET else 0.0,
            "token_pct": round(100 * tokens / config.DAILY_TOKEN_BUDGET, 1) if config.DAILY_TOKEN_BUDGET else 0.0}


def _maybe_warn():
    u = usage_today()
    pct = max(u["call_pct"], u["token_pct"])
    if 70 <= pct < 75:
        print(f"[usage] warning: {u['calls']} calls / {u['tokens']} tokens today "
              f"({pct}% of the configured daily budget)")


def over_budget() -> bool:
    u = usage_today()
    if config.DAILY_CALL_BUDGET and u["calls"] >= config.DAILY_CALL_BUDGET:
        return True
    return bool(config.DAILY_TOKEN_BUDGET and u["tokens"] >= config.DAILY_TOKEN_BUDGET)


# ---------------------------------------------------------------- public API
def chat_json(system: str, user: str, max_tokens: int = 3000, temperature: float = 0.3,
              model: str = None, cheap: bool = False, optional: bool = False) -> dict:
    """Try each provider in order. `optional=True` calls are skipped once the daily budget is spent."""
    if optional and over_budget():
        raise BudgetExhausted("daily budget reached")
    provs = chain()
    if not provs:
        raise AllProvidersDown("No LLM provider is configured. Set GROQ_API_KEY in .env.")

    last = None
    for p in provs:
        def sink(tin, tout, _name=p["name"]):
            record(_name, tin, tout)
        try:
            return _chat(system, user, max_tokens=max_tokens, temperature=temperature,
                         model=model or (p["cheap"] if cheap else p["model"]),
                         base=p["base"], key=p["key"], on_usage=sink)
        except GroqError as e:
            print(f"[llm] {p['name']} failed: {str(e)[:160]}")
            last = e
    raise AllProvidersDown(str(last))


def transcribe(audio: bytes, filename: str, content_type: str, prompt: str = "") -> dict:
    """Speech-to-text. Only Groq's Whisper endpoint is wired up, so there is no failover."""
    provs = chain()
    if not provs:
        raise AllProvidersDown("No transcription provider is configured.")
    out = _transcribe(audio, filename, content_type, prompt)
    record(provs[0]["name"], 0, 0)
    return out
