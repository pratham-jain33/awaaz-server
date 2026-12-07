"""RSS headline fetching and full-article extraction. Every network call is failure-tolerant."""
import re
import time
from datetime import datetime, timedelta, timezone

import feedparser
import httpx
import trafilatura

from . import config

# (outlet, feed url). If a feed breaks it is simply skipped. Edit freely.
FEEDS = [
    ("The Hindu", "https://www.thehindu.com/news/national/feeder/default.rss"),
    ("The Hindu", "https://www.thehindu.com/business/feeder/default.rss"),
    ("The Hindu", "https://www.thehindu.com/news/international/feeder/default.rss"),
    ("Indian Express", "https://indianexpress.com/section/india/feed/"),
    ("Indian Express", "https://indianexpress.com/section/world/feed/"),
    ("Indian Express", "https://indianexpress.com/section/business/feed/"),
    ("BBC", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("BBC", "https://feeds.bbci.co.uk/news/business/rss.xml"),
    ("The Guardian", "https://www.theguardian.com/world/rss"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
    ("NDTV", "https://feeds.feedburner.com/ndtvnews-top-stories"),
    ("Times of India", "https://timesofindia.indiatimes.com/rssfeedstopstories.cms"),
]

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
      "Accept": "*/*"}


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def parse_feed(content: bytes, outlet: str, max_age_hours: int, per_feed: int) -> list[dict]:
    parsed = feedparser.parse(content)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
    out = []
    for e in parsed.entries[: per_feed * 2]:
        title, link = _clean(e.get("title", "")), e.get("link", "")
        if not title or not link:
            continue
        pub = e.get("published_parsed") or e.get("updated_parsed")
        if pub:
            dt = datetime.fromtimestamp(time.mktime(pub), tz=timezone.utc)
            if dt < cutoff:
                continue
        out.append({"source": outlet, "title": title, "url": link, "summary": _clean(e.get("summary", ""))[:200]})
        if len(out) >= per_feed:
            break
    return out


def fetch_headlines(max_age_hours: int = config.HEADLINE_MAX_AGE_HOURS, per_feed: int = 12, total: int = 110) -> list[dict]:
    items, seen = [], set()
    with httpx.Client(headers=UA, follow_redirects=True, timeout=15) as client:
        for outlet, url in FEEDS:
            try:
                r = client.get(url)
                r.raise_for_status()
                batch = parse_feed(r.content, outlet, max_age_hours, per_feed)
            except Exception as e:
                print(f"[news] feed failed {outlet} {url}: {e}")
                continue
            for it in batch:
                key = re.sub(r"[^a-z0-9]", "", it["title"].lower())[:60]
                if key in seen:
                    continue
                seen.add(key)
                items.append(it)
    items = items[:total]
    for i, it in enumerate(items):
        it["id"] = i
    return items


def fetch_article_text(url: str) -> str:
    """Download a page and extract the main article text. Returns '' on any failure."""
    try:
        r = httpx.get(url, headers=UA, follow_redirects=True, timeout=20)
        if r.status_code != 200:
            return ""
        text = trafilatura.extract(r.text, include_comments=False, include_tables=False, favor_precision=True)
        return (text or "").strip()
    except Exception as e:
        print(f"[news] article failed {url}: {e}")
        return ""
