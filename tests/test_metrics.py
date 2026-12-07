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
