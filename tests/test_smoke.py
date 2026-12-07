"""End-to-end smoke test with Groq and the network mocked. Run: pytest -q"""
import os
import tempfile

import pytest

os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["APP_TOKEN"] = "t"
os.environ["GROQ_API_KEY"] = "x"

from fastapi.testclient import TestClient  # noqa: E402

from server import main, news, pipeline  # noqa: E402

H = {"X-Device": "test-device-0001"}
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


def fake_chat(system, user, max_tokens=3000, temperature=0.3, **kw):
    if "news editor" in system:
        return {"stories": [{"slot": s, "title": f"Story {s}", "why": "", "article_ids": [0, 1]} for s in ("india", "world", "wildcard")]}
    if "editor of a current-affairs" in system:
        return DOSSIER
    if "hint ladder" in system:
        return {f: {"1": f"A lens on {f}.", "2": f"Categories such as one item in {f}?", "3": f"You have not considered one item in {f}."}
                for f in ("affected", "stakeholders", "worries", "upsides", "prediction")}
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


def test_no_login_screen_needed():
    """A brand-new device is a valid user: no 401, no token, its own empty progress."""
    r = client.get("/api/today")           # no X-Device at all
    assert r.status_code == 200
    r = client.get("/api/today", headers={"X-Device": "fresh-device-0000"})
    assert r.status_code == 200
    assert r.json()["streak"] == 0


def test_admin_routes_require_token():
    assert client.post("/api/ingest").status_code == 401
    assert client.post("/api/ingest", headers={"X-Token": "wrong"}).status_code == 401


def test_today_never_starts_a_build():
    """Opening the app must not trigger LLM work; the cron job owns that."""
    pipeline.STATE["error"] = None
    r = client.get("/api/today", headers=H).json()
    assert r["stories"] == []
    assert r["building"] is False
    assert r["error"] == "Today's stories are not ready yet."


def test_full_flow():
    pipeline.STATE["error"] = None
    started = client.post("/api/admin/build", headers={"X-Token": "t"})
    assert started.status_code == 200 and started.json()["started"] is True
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


def test_grading_failure_keeps_everything():
    """A failed grade must not 502 and must not lose the recording or the delivery report."""
    from server import config
    from server.groq_client import GroqError

    sid = client.post("/api/stories/1/sessions", headers=H, json={}).json()["id"]
    audio = {"audio": ("a.webm", b"x" * 5000, "audio/webm")}
    assert client.post(f"/api/sessions/{sid}/turns", headers=H, data={"idx": 0, "question": "q"}, files=audio).status_code == 200
    assert list(config.AUDIO_DIR.glob(f"{sid}-0.*")), "the recording must be written to disk on upload"

    def boom(*a, **k):
        raise GroqError('LLM error 400: {"error":{"message":"Failed to generate JSON"}}')

    good = main.chat_json
    main.chat_json = boom
    try:
        r = client.post(f"/api/sessions/{sid}/finish", headers=H)
    finally:
        main.chat_json = good
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["finished"] is False and body["result"]["pending"] is True
    assert body["result"]["metrics"]["words"] > 0
    assert "Failed to generate JSON" not in body["result"]["error"]

    # it must still be reachable from the Progress list, flagged as unscored
    listed = {s["id"]: s for s in client.get("/api/progress", headers=H).json()["sessions"]}
    assert listed[sid]["pending"] is True

    again = client.post(f"/api/sessions/{sid}/finish", headers=H).json()
    assert again["finished"] is True and again["result"]["total"] > 0
    assert again["turns"][0]["has_audio"] is True

    listed = {s["id"]: s for s in client.get("/api/progress", headers=H).json()["sessions"]}
    assert listed[sid]["pending"] is False and listed[sid]["total"] > 0

    # every scored story can point at its latest session
    assert client.get("/api/stories/1", headers=H).json()["last_session"] == sid


def test_hints_are_precomputed():
    """15 hints per story, and every level 1-3 is served with zero LLM calls."""
    from server import db
    per_story = db.rows("SELECT story_id, COUNT(*) c FROM story_hints GROUP BY story_id")
    assert len(per_story) == 3 and all(r["c"] == 15 for r in per_story), per_story

    def boom(*a, **k):
        raise AssertionError("a cached hint must never call the LLM")

    good = main.chat_json
    main.chat_json = boom
    try:
        for field in ("affected", "stakeholders", "worries", "upsides", "prediction"):
            texts = []
            for level in (1, 2, 3):
                r = client.post("/api/stories/1/hint", headers=H, json={"field": field, "level": level})
                assert r.status_code == 200, r.text
                texts.append(r.json()["hint"])
            assert len(set(texts)) == 3, f"levels must differ for {field}: {texts}"
            reveal = client.post("/api/stories/1/hint", headers=H, json={"field": field, "level": 4}).json()
            assert reveal["reveal"]
    finally:
        main.chat_json = good


def test_usage_is_accounted():
    from server import llm_router as R
    before = R.usage_today()["calls"]
    R.record("groq", 100, 50)
    u = R.usage_today()
    assert u["calls"] == before + 1
    assert u["tokens"] >= 150
    assert u["providers"][0]["provider"] == "groq"


def test_router_fails_over_then_gives_up(monkeypatch):
    from server import llm_router as R

    seen = []

    def flaky(system, user, **kw):
        seen.append(kw["key"])
        if kw["key"] == "bad":
            raise main.GroqError("429 rate limit reached")
        return {"ok": True}

    monkeypatch.setattr(R, "_chat", flaky)
    monkeypatch.setattr(R, "chain", lambda: [
        {"name": "groq", "base": "b1", "key": "bad", "model": "m", "cheap": "c"},
        {"name": "gemini", "base": "b2", "key": "good", "model": "m", "cheap": "c"},
    ])
    assert R.chat_json("s", "u") == {"ok": True}
    assert seen == ["bad", "good"]

    def down(system, user, **kw):
        raise main.GroqError("503 service unavailable")

    monkeypatch.setattr(R, "_chat", down)
    with pytest.raises(R.AllProvidersDown):
        R.chat_json("s", "u")


def test_budget_only_blocks_optional_calls(monkeypatch):
    from server import llm_router as R

    monkeypatch.setattr(R, "over_budget", lambda: True)
    with pytest.raises(R.BudgetExhausted):
        R.chat_json("s", "u", optional=True)

    monkeypatch.setattr(R, "chain", lambda: [{"name": "groq", "base": "b", "key": "k", "model": "m", "cheap": "c"}])
    monkeypatch.setattr(R, "_chat", lambda *a, **k: {"ok": True})
    assert R.chat_json("s", "u") == {"ok": True}   # think/finish must still run


def test_two_keys_for_one_provider_refuses_to_start(monkeypatch):
    from server import llm_router as R
    R.assert_single_key()                          # one key: fine
    monkeypatch.setenv("GROQ_API_KEY_2", "a-second-key")
    with pytest.raises(RuntimeError):
        R.assert_single_key()


def test_admin_usage_route():
    assert client.get("/api/admin/usage").status_code == 401
    r = client.get("/api/admin/usage", headers={"X-Token": "t"})
    assert r.status_code == 200
    body = r.json()
    assert body["calls"] >= 1 and "call_pct" in body and body["call_budget"] > 0


def test_devices_are_isolated():
    """Two devices must never see each other's progress."""
    A = {"X-Device": "device-aaaa-1111"}
    B = {"X-Device": "device-bbbb-2222"}
    sid = client.get("/api/today", headers=A).json()["stories"][0]["id"]
    client.post(f"/api/stories/{sid}/read", headers=A)
    client.post(f"/api/stories/{sid}/think", headers=A, json={
        "answers": {"affected": "a", "stakeholders": "b", "worries": "c", "upsides": "d", "prediction": ""},
        "hints": {}})

    a = client.get(f"/api/stories/{sid}", headers=A).json()
    b = client.get(f"/api/stories/{sid}", headers=B).json()
    assert a["read_at"] and a["think_score"] is not None
    assert b["read_at"] is None and b["think_score"] is None

    assert client.get("/api/progress", headers=A).json()["thinks"]
    assert client.get("/api/progress", headers=B).json()["thinks"] == []

    # one device cannot read the other's session
    sess = client.post(f"/api/stories/{sid}/sessions", headers=A, json={}).json()
    assert client.get(f"/api/sessions/{sess['id']}", headers=B).status_code == 404


# ------------------------------------------------------------------ WP5: ads
AD_H = {"X-Device": "ads-device-0001"}


def test_ads_start_clean_and_are_reported_on_today():
    s = client.get("/api/ads/state", headers=AD_H).json()
    assert s["ad_free_until"] is None and s["rewarded_today"] == 0
    assert s["placements_enabled"] is True and s["rewarded_cap"] == 3
    assert client.get("/api/today", headers=AD_H).json()["ad_state"]["rewarded_today"] == 0


def test_client_reported_completion_is_refused_when_dev_ads_off(monkeypatch):
    """A forged client call must not move the ad-free bank in a shipped build."""
    monkeypatch.setattr(main.config, "DEV_ADS", False)
    r = client.post("/api/ads/complete", headers=AD_H, json={"placement": "retry"})
    assert r.status_code == 403
    assert client.get("/api/ads/state", headers=AD_H).json()["rewarded_today"] == 0


def test_three_completions_unlock_24_hours_ad_free(monkeypatch):
    from server import db
    monkeypatch.setattr(main.config, "DEV_ADS", True)
    H2 = {"X-Device": "ads-device-bank"}
    for _ in range(3):
        assert client.post("/api/ads/complete", headers=H2, json={"placement": "retry"}).status_code == 200
    s = client.get("/api/ads/state", headers=H2).json()
    assert s["rewarded_today"] == 3
    assert s["ad_free_until"] and s["ad_free_until"] > db.now_utc()
    assert s["placements_enabled"] is False          # every placement is off
    assert client.get("/api/today", headers=H2).json()["ad_state"]["ad_free_until"] == s["ad_free_until"]


def test_unknown_placement_is_rejected(monkeypatch):
    monkeypatch.setattr(main.config, "DEV_ADS", True)
    assert client.post("/api/ads/complete", headers=AD_H, json={"placement": "banner"}).status_code == 422


def test_ssv_signature_is_verified(monkeypatch):
    """A correctly signed AdMob callback counts; a forged or replayed one does not."""
    import base64, time
    from urllib.parse import quote
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from server import ads_ssv

    key = ec.generate_private_key(ec.SECP256R1())
    monkeypatch.setattr(ads_ssv, "_load_keys", lambda force=False: {"42": key.public_key()})

    # Use whatever unit the server is configured with, so this test does not
    # depend on whether .env holds a real AdMob unit id.
    unit = main.config.ADMOB_REWARDED_UNIT_ID or "123"
    q = (f"ad_network=5450213213286189855&ad_unit={unit}&custom_data=extra_story&reward_amount=1"
         f"&reward_item=coins&timestamp={int(time.time() * 1000)}&transaction_id=txn-aaa"
         "&user_id=ssv-device-0001")
    sig = quote(base64.b64encode(key.sign(q.encode(), ec.ECDSA(hashes.SHA256()))).decode(), safe="")

    assert client.get(f"/api/ads/ssv?{q}&signature={sig}&key_id=42").status_code == 200
    assert client.get("/api/ads/state", headers={"X-Device": "ssv-device-0001"}).json()["rewarded_today"] == 1

    # the same transaction again: signed, but already counted
    assert client.get(f"/api/ads/ssv?{q}&signature={sig}&key_id=42").status_code == 200
    assert client.get("/api/ads/state", headers={"X-Device": "ssv-device-0001"}).json()["rewarded_today"] == 1

    # a tampered query no longer verifies
    bad = q.replace("custom_data=extra_story", "custom_data=rapid_fire")
    assert client.get(f"/api/ads/ssv?{bad}&signature={sig}&key_id=42").status_code == 403

    # a valid signature for a different ad unit is refused
    if main.config.ADMOB_REWARDED_UNIT_ID:
        other = q.replace(f"ad_unit={unit}", "ad_unit=9999999999")
        other_sig = quote(base64.b64encode(key.sign(other.encode(), ec.ECDSA(hashes.SHA256()))).decode(), safe="")
        assert client.get(f"/api/ads/ssv?{other}&signature={other_sig}&key_id=42").status_code == 400


def test_stale_ssv_is_refused(monkeypatch):
    import base64, time
    from urllib.parse import quote
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from server import ads_ssv

    key = ec.generate_private_key(ec.SECP256R1())
    monkeypatch.setattr(ads_ssv, "_load_keys", lambda force=False: {"7": key.public_key()})
    old = int(time.time()) - 7200
    q = f"timestamp={old}&transaction_id=txn-old&user_id=ssv-device-0002"
    sig = quote(base64.b64encode(key.sign(q.encode(), ec.ECDSA(hashes.SHA256()))).decode(), safe="")
    assert client.get(f"/api/ads/ssv?{q}&signature={sig}&key_id=7").status_code == 400


def test_archive_gives_a_fourth_story():
    """`extra_story` costs no inference: it reopens an older dossier."""
    from server import db
    db.run("INSERT INTO stories(day,slot,title,tag,dossier,sources,created_at) VALUES(?,?,?,?,?,?,?)",
           ("2020-01-01", "india", "An old story", "policy", db.j(DOSSIER), db.j([]), db.now_utc()))
    a = client.get("/api/archive", headers={"X-Device": "archive-device-1"}).json()
    assert a["title"] == "An old story" and a["day"] == "2020-01-01"


# ------------------------------------------------------------------ WP6: mailing list
def test_pay_interest_is_idempotent():
    from server import db
    before = db.row("SELECT COUNT(*) n FROM pay_interest")["n"]
    assert client.post("/api/pay-interest", json={"email": "Reader@Example.com"}).json() == {"ok": True}
    assert db.row("SELECT COUNT(*) n FROM pay_interest")["n"] == before + 1
    # the same address again: no new row, same answer
    assert client.post("/api/pay-interest", json={"email": "reader@example.com"}).json() == {"ok": True}
    assert db.row("SELECT COUNT(*) n FROM pay_interest")["n"] == before + 1


def test_pay_interest_rejects_junk_readably():
    r = client.post("/api/pay-interest", json={"email": "not-an-email"})
    assert r.status_code == 422
    assert "email" in r.json()["detail"].lower()
    assert client.post("/api/pay-interest", json={"email": "a@b"}).status_code == 422   # too short


def test_no_payment_processing_exists():
    """The repo contains a mailing list and nothing that could take money."""
    import pathlib
    banned = ("stripe", "razorpay", "paypal", "checkout", "purchase_token", "purchasetoken",
              "billingclient", "in_app_purchase", "inapppurchase", "subscription_price",
              "credit_card", "card_number", "₹", "€")
    root = pathlib.Path(__file__).resolve().parent.parent
    hits = []
    for sub in ("server", "web"):
        for p in (root / sub).rglob("*"):
            if p.suffix.lower() not in (".py", ".js", ".html", ".css", ".json", ".webmanifest"):
                continue
            text = p.read_text(encoding="utf-8", errors="ignore").lower()
            hits += [f"{p.name}:{b}" for b in banned if b in text]
    assert not hits, hits


def test_ad_client_behaviour_in_a_headless_dom():
    """web/ads.js has no Python surface, so its logic is checked by a Node harness
    that runs the real file against a stub DOM. Skipped where Node is absent."""
    import pathlib, shutil, subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    root = pathlib.Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "scripts" / "check_ads.mjs")],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "14/14 checks passed" in r.stdout
