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
