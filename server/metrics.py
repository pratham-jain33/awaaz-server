"""Deterministic delivery metrics from Whisper word timestamps. No LLM involved."""
import re
from collections import Counter

PAUSE = 0.8        # seconds; a gap this long counts as a pause
LONG_PAUSE = 2.0   # seconds

HARD_FILLERS = {"um", "umm", "uh", "uhh", "uhm", "er", "erm", "hmm", "hm", "mm", "mmm", "ah", "eh"}
SOFT_1 = {"like", "basically", "actually", "literally", "right", "okay"}
SOFT_2 = {("you", "know"), ("i", "mean"), ("kind", "of"), ("sort", "of")}
STOP = set("""the a an and or but of to in on at for with by from is are was were be been being it this that
these those as not no i you he she we they them his her our their its my your will would can could should may
might do does did have has had so if then than there here what which who whom whose how why when where about
into over under also just very more most""".split())


def norm(w: str) -> str:
    return re.sub(r"[^a-z0-9']", "", (w or "").lower())


def mattr(tokens, window=50) -> float:
    """Moving-average type-token ratio: vocabulary variety that doesn't punish long answers."""
    n = len(tokens)
    if n == 0:
        return 0.0
    if n <= window:
        return len(set(tokens)) / n
    ratios = [len(set(tokens[i:i + window])) / window for i in range(n - window + 1)]
    return sum(ratios) / len(ratios)


def pace_score(wpm: float) -> float:
    if wpm <= 0:
        return 0.0
    if 120 <= wpm <= 160:
        return 100.0
    if wpm < 120:
        return max(0.0, 100 * (wpm - 70) / 50)
    return max(0.0, 100 * (210 - wpm) / 50)


def compute_metrics(turns) -> dict:
    """turns: list of word-lists, each word = {'word','start','end'}. Gaps are only measured inside a turn."""
    total_words = 0
    speaking = 0.0
    pauses = long_pauses = hesitations = 0
    pause_time = longest = 0.0
    hard = soft = repeats = 0
    detail = Counter()
    tokens = []

    for words in turns:
        ws = [(norm(w.get("word", "")), float(w.get("start", 0)), float(w.get("end", 0)), w.get("word", ""))
              for w in (words or [])]
        ws = [x for x in ws if x[0]]
        if not ws:
            continue
        total_words += len(ws)
        speaking += max(0.0, ws[-1][2] - ws[0][1])

        for i, (t, s, e, raw) in enumerate(ws):
            tokens.append(t)
            if t in HARD_FILLERS:
                hard += 1
                detail[t] += 1
            elif t in SOFT_1:
                soft += 1
                detail[t] += 1
            if i + 1 < len(ws) and (t, ws[i + 1][0]) in SOFT_2:
                soft += 1
                detail[t + " " + ws[i + 1][0]] += 1
            if i > 0 and t == ws[i - 1][0] and not t.isdigit():
                repeats += 1
            if i > 0:
                gap = s - ws[i - 1][2]
                if gap >= PAUSE:
                    pauses += 1
                    pause_time += gap
                    longest = max(longest, gap)
                    if gap >= LONG_PAUSE:
                        long_pauses += 1
                    prev_raw = ws[i - 1][3].strip()
                    if not prev_raw.endswith((".", "?", "!")):
                        hesitations += 1  # paused mid-sentence = probably searching for words

    minutes = speaking / 60 if speaking > 0 else 0
    wpm = total_words / minutes if minutes else 0.0
    per100 = lambda n: (n / total_words * 100) if total_words else 0.0
    per_min = lambda n: (n / minutes) if minutes else 0.0

    content = [t for t in tokens if t not in STOP and len(t) > 2]
    repeated_words = [w for w, c in Counter(content).most_common(5) if c >= 4]

    m = {
        "words": total_words,
        "speaking_seconds": round(speaking, 1),
        "wpm": round(wpm),
        "pauses": pauses,
        "long_pauses": long_pauses,
        "hesitations": hesitations,
        "pause_seconds": round(pause_time, 1),
        "longest_pause": round(longest, 1),
        "filler_hard": hard,
        "filler_soft": soft,
        "filler_detail": dict(detail.most_common(8)),
        "fillers_per_100": round(per100(hard + 0.5 * soft), 1),
        "repeats": repeats,
        "repeated_words": repeated_words,
        "vocab_variety": round(mattr(content), 2),
    }

    # --- fluency score 0-100 ---
    s_pace = pace_score(wpm)
    s_pause = max(0.0, 100 - max(0.0, per_min(hesitations) - 2) * 12 - long_pauses * 5)
    s_fill = max(0.0, 100 - per100(hard + 0.5 * soft) * 12)
    s_rep = max(0.0, 100 - per100(repeats) * 15)
    fluency = 0.3 * s_pace + 0.3 * s_pause + 0.3 * s_fill + 0.1 * s_rep if total_words >= 10 else 0.0
    m["fluency_parts"] = {"pace": round(s_pace), "pauses": round(s_pause),
                          "fillers": round(s_fill), "repeats": round(s_rep)}
    m["fluency"] = round(fluency)
    return m
