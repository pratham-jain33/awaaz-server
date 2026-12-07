"""Thin Groq client using plain httpx (OpenAI-compatible endpoints). No SDK needed."""
import json
import re
import time

import httpx

from . import config


class GroqError(Exception):
    pass


def _headers(key: str = None):
    token = key if key is not None else config.GROQ_API_KEY
    if not token:
        raise GroqError("No API key is configured for this provider")
    return {"Authorization": f"Bearer {token}"}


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


JSON_ERROR_MARKERS = ("failed to generate json", "json_validate_failed", "failed_generation")
STRICT = "\n\nReturn ONLY one valid JSON object. No prose, no code fences."


def _looks_like_json_error(r: httpx.Response) -> bool:
    """Groq answers 400 when its own structured-output check rejects the generation."""
    t = (r.text or "").lower()
    return any(m in t for m in JSON_ERROR_MARKERS)


def _estimate_tokens(text: str) -> int:
    return max(1, len(text or "") // 4)


def chat_json(system: str, user: str, max_tokens: int = 3000, temperature: float = 0.3,
              model: str = None, base: str = None, key: str = None, on_usage=None) -> dict:
    """Call an OpenAI-compatible chat endpoint and return a parsed JSON object.

    Every failure here is transient in practice, so all of them are retried:
    429 (tokens per minute), 5xx, a 400 "Failed to generate JSON" from Groq's own
    JSON validator, and a 200 whose content does not parse.
    """
    base = base or config.GROQ_BASE
    body = {
        "model": model or config.LLM_MODEL,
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
    for attempt in range(1, 6):
        try:
            r = httpx.post(f"{base}/chat/completions", headers=_headers(key),
                           json=body, timeout=120)
        except httpx.HTTPError as e:
            last_err = f"network: {e}"
            time.sleep(2 * attempt)
            continue

        if r.status_code == 400 and "reasoning_effort" in r.text and "reasoning_effort" in body:
            body.pop("reasoning_effort")  # model doesn't support it; retry without
            continue
        if r.status_code == 400 and _looks_like_json_error(r):
            # Usually a generation that got cut off. Ask again, stricter, with more room.
            last_err = "the model produced invalid JSON"
            body["messages"][-1]["content"] = user + STRICT
            if isinstance(body.get("max_completion_tokens"), int) and body["max_completion_tokens"] < 3000:
                body["max_completion_tokens"] = 3000
            time.sleep(1.5 * attempt)
            continue
        if r.status_code == 429 or r.status_code >= 500:
            last_err = f"{r.status_code}: {r.text[:200]}"
            if r.status_code == 429 and "tokens per minute" in (r.text or "").lower():
                # The request itself is too big for the remaining budget: ask for less next time.
                mc = body.get("max_completion_tokens")
                if isinstance(mc, int) and mc > 1400:
                    body["max_completion_tokens"] = max(1400, mc // 2)
            time.sleep(_sleep_for(r, attempt))
            continue
        if r.status_code != 200:
            raise GroqError(f"LLM error {r.status_code}: {r.text[:300]}")

        try:
            payload = r.json()
            choice = payload["choices"][0]
            if choice.get("finish_reason") == "length":
                raise ValueError("response cut off at the token limit")
            parsed = _extract_json(choice["message"]["content"])
            if on_usage:
                u = payload.get("usage") or {}
                on_usage(int(u.get("prompt_tokens") or _estimate_tokens(system + user)),
                         int(u.get("completion_tokens") or _estimate_tokens(choice["message"]["content"])))
            return parsed
        except Exception as e:  # bad JSON -> ask again, stricter
            last_err = f"bad json: {e}"
            body["messages"][-1]["content"] = user + STRICT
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
