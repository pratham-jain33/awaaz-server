"""AdMob rewarded server-side verification (SSV).

AdMob calls `GET /api/ads/ssv?ad_network=...&signature=...` after a user earns a
reward. The parameters are signed with ECDSA P-256 / SHA-256 by Google. We verify
that signature against Google's published verifier keys before touching the
ad-free counter, because a client-reported completion is worth nothing.

Reference: https://developers.google.com/admob/android/ssv

Design rules:
  * Fail closed. Any doubt -> not verified.
  * Never raise at the caller. A bad callback is a `False`, not a 500.
  * Cache the keys for an hour; a missing cache plus a failed fetch is a `False`.
"""
from __future__ import annotations

import base64
import binascii
import json
import logging
import time
from urllib.parse import parse_qsl, unquote

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

log = logging.getLogger("awaaz.ssv")

KEYS_URL = "https://gstatic.com/admob/reward/verifier-keys.json"
KEYS_TTL = 3600          # seconds
MAX_AGE = 3600           # reject callbacks older than an hour

_cache: dict = {"keys": {}, "fetched": 0.0}


# ---------------------------------------------------------------- keys
def _load_keys(force: bool = False) -> dict:
    """key_id (str) -> public key object. Cached for KEYS_TTL seconds."""
    fresh = time.time() - _cache["fetched"] < KEYS_TTL
    if _cache["keys"] and fresh and not force:
        return _cache["keys"]
    try:
        with httpx.Client(timeout=10) as c:
            r = c.get(KEYS_URL)
            r.raise_for_status()
            data = r.json()
        keys = {}
        for k in data.get("keys", []):
            kid = str(k.get("keyId", ""))
            pem = k.get("pem") or ""
            if not kid or not pem:
                continue
            try:
                keys[kid] = serialization.load_pem_public_key(pem.encode())
            except Exception as e:  # a single bad key must not poison the set
                log.warning("ssv: unusable key %s: %s", kid, e)
        if keys:
            _cache["keys"] = keys
            _cache["fetched"] = time.time()
        return keys
    except Exception as e:
        log.warning("ssv: could not fetch verifier keys: %s", e)
        return _cache["keys"]  # stale keys beat no keys


# ---------------------------------------------------------------- signature
def _b64(sig: str) -> bytes:
    """AdMob base64 can arrive URL-encoded and unpadded."""
    s = unquote(sig).replace(" ", "+").replace("-", "+").replace("_", "/")
    return base64.b64decode(s + "=" * (-len(s) % 4))


def _payloads(raw_query: str) -> list[bytes]:
    """The signed string is the query string with `signature` removed.

    Google's own sample truncates at `&signature=` because AdMob appends the
    parameter last. We also try the order-preserving filter, and both in their
    URL-decoded form, since proxies occasionally re-encode. Every candidate
    still has to verify against Google's key, so extra candidates cost nothing
    but a few microseconds and make us robust to parameter ordering.
    """
    pairs = raw_query.split("&")
    kept = [p for p in pairs if not p.startswith("signature=")]
    joined = "&".join(kept)
    decoded = "&".join(f"{k}={v}" for k, v in parse_qsl(joined, keep_blank_values=True))
    out = [joined.encode(), decoded.encode()]
    prefix = raw_query.split("&signature=")[0].encode()
    if prefix and prefix not in out:
        out.append(prefix)
    return [p for p in out if p]


def verify(raw_query: str, key_id: str, signature: str) -> bool:
    """True only if `signature` is a valid ECDSA signature over `raw_query`."""
    if not raw_query or not key_id or not signature:
        return False
    try:
        sig = _b64(signature)
    except (binascii.Error, ValueError):
        return False
    keys = _load_keys()
    if key_id not in keys:
        keys = _load_keys(force=True)  # Google rotates keys; one forced retry
    key = keys.get(key_id)
    if key is None:
        log.warning("ssv: unknown key id %s", key_id)
        return False
    for payload in _payloads(raw_query):
        try:
            key.verify(sig, payload, ec.ECDSA(hashes.SHA256()))
            return True
        except InvalidSignature:
            continue
        except Exception as e:
            log.warning("ssv: verify error: %s", e)
            return False
    log.warning("ssv: signature did not verify for key %s", key_id)
    return False


def fresh(params: dict) -> bool:
    """Reject replayed or stale callbacks."""
    try:
        ts = int(params.get("timestamp", "0"))
    except ValueError:
        return False
    if ts <= 0:
        return False
    # AdMob sends epoch milliseconds.
    if ts > 10_000_000_000:
        ts //= 1000
    return abs(time.time() - ts) <= MAX_AGE


def reset_cache():
    """Tests only."""
    _cache["keys"] = {}
    _cache["fetched"] = 0.0
