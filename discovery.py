"""
Multi-source trending topic discovery.

Aggregates the latest technology / cybersecurity / developer topics from a
wide range of independent sources (DuckDuckGo news+text, YouTube Data API,
Hacker News, GitHub, NVD/CVE, RSS feeds) instead of relying on a single
platform or hardcoded keywords.

Public API:
    discover_trending(top_n=12, field="", api_key="", timeout=15) -> List[TrendingTopic]

Each returned item is a normal youtube_trending.TrendingTopic carrying a
ready-made topic_dict, so it plugs straight into the existing pipeline.
"""

import datetime
import re
import time
import xml.etree.ElementTree as ET
from typing import List, Optional

import requests

from youtube_trending import (
    TrendingTopic,
    build_topic_dict,
    clean_title,
    keyword_score,
    FIELD_KEYWORDS,
    _kw_match,
    _SHORT_RE,
    _HASHTAG_RE,
)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

# RSS feeds that are (as of 2026) still reachable. Dead ones are skipped.
RSS_FEEDS = [
    ("Hacker News", "https://hnrss.org/frontpage"),
    ("BleepingComputer", "https://www.bleepingcomputer.com/feed/"),
    ("The Hacker News", "https://feeds.feedburner.com/TheHackersNews"),
    ("Krebs on Security", "https://krebsonsecurity.com/feed/"),
    ("TechCrunch", "https://techcrunch.com/feed/"),
    ("Ars Technica", "https://feeds.arstechnica.com/arstechnica/index"),
    ("GitHub Blog", "https://github.blog/feed/"),
]

# Search queries rotated for breadth. Not a fixed topic list - just seeds.
SEARCH_QUERIES = [
    "technology news",
    "programming tutorial",
    "AI machine learning",
    "cybersecurity vulnerability",
    "software development tools",
    "PHP security",
    "latest tech release",
]

TECH_KEYWORDS = [
    "ai", "gpt", "llm", "python", "php", "javascript", "security", "vulnerability",
    "cve", "cloud", "docker", "kubernetes", "linux", "windows", "data", "gpu",
    "framework", "developer", "programming", "cybersecurity", "exploit", "patch",
]


def _log(msg: str) -> None:
    print(f"  [discovery] {msg}")


def _safe(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except Exception as e:
        _log(f"{fn.__name__} failed: {e}")
        return None


# ---------------------------------------------------------------------------
# Source: DuckDuckGo news + text
# ---------------------------------------------------------------------------

def _from_ddgs_news(top_n: int) -> List[TrendingTopic]:
    out = []
    try:
        from ddgs import DDGS
        ddgs = DDGS()
        for q in SEARCH_QUERIES[:4]:
            try:
                results = list(ddgs.news(q, max_results=max(3, top_n // 2)))
            except Exception as e:
                _log(f"ddgs news '{q}' failed: {e}")
                continue
            for r in results or []:
                title = clean_title(r.get("title", ""))
                if not title or _SHORT_RE.search(title.lower()):
                    continue
                if keyword_score(title) < 1 and not any(k in title.lower() for k in TECH_KEYWORDS):
                    continue
                out.append(TrendingTopic(
                    title=title,
                    channel=r.get("source", "") or "DuckDuckGo News",
                    url=r.get("url", "") or r.get("href", ""),
                    published=r.get("date", "") or "",
                    source="ddgs-news",
                    score=12 + keyword_score(title),
                    topic_dict=build_topic_dict(title),
                ))
    except Exception as e:
        _log(f"ddgs import/usage failed: {e}")
    return out


def _from_ddgs_text(top_n: int) -> List[TrendingTopic]:
    out = []
    try:
        from ddgs import DDGS
        ddgs = DDGS()
        for q in SEARCH_QUERIES[:3]:
            try:
                results = list(ddgs.text(q, max_results=max(3, top_n // 2)))
            except Exception as e:
                _log(f"ddgs text '{q}' failed: {e}")
                continue
            for r in results or []:
                title = clean_title(r.get("title", ""))
                if not title or _SHORT_RE.search(title.lower()):
                    continue
                if keyword_score(title) < 1:
                    continue
                out.append(TrendingTopic(
                    title=title,
                    channel="DuckDuckGo",
                    url=r.get("href", "") or r.get("url", ""),
                    published="",
                    source="ddgs-text",
                    score=8 + keyword_score(title),
                    topic_dict=build_topic_dict(title),
                ))
    except Exception as e:
        _log(f"ddgs text failed: {e}")
    return out


# ---------------------------------------------------------------------------
# Source: YouTube Data API
# ---------------------------------------------------------------------------

def _from_youtube(top_n: int, api_key: str) -> List[TrendingTopic]:
    out = []
    if not api_key:
        return out
    try:
        from googleapiclient.discovery import build
        import datetime
        yt = build("youtube", "v3", developerKey=api_key)
        # mostPopular S&T chart
        resp = yt.videos().list(
            part="snippet,contentDetails",
            chart="mostPopular",
            videoCategoryId="28",
            regionCode="US",
            maxResults=min(max(top_n * 2, 20), 50),
        ).execute()
        for v in resp.get("items", []):
            sn = v.get("snippet", {}) or {}
            title = clean_title(sn.get("title", ""))
            if not title:
                continue
            dur = 0
            cd = v.get("contentDetails", {}) or {}
            dur_str = cd.get("duration", "")
            m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", dur_str or "")
            if m:
                h, mi, s = m.groups()
                dur = int(h or 0) * 3600 + int(mi or 0) * 60 + int(s or 0)
            if dur and dur < 120:
                continue
            if _SHORT_RE.search(title.lower()):
                continue
            if _HASHTAG_RE.search(title):
                title = _HASHTAG_RE.sub("", title).strip()
                if not title:
                    continue
            out.append(TrendingTopic(
                title=title,
                channel=sn.get("channelTitle", ""),
                url=f"https://www.youtube.com/watch?v={v['id']}",
                published=sn.get("publishedAt", ""),
                source="youtube-api",
                score=20 + keyword_score(title),
                topic_dict=build_topic_dict(title),
            ))
        # Recent search supplement
        week_ago = (datetime.datetime.now(datetime.timezone.utc)
                    - datetime.timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for q in ["technology news", "programming tutorial", "AI machine learning"]:
            try:
                sresp = yt.search().list(
                    part="snippet", q=q, type="video", order="viewCount",
                    publishedAfter=week_ago, regionCode="US",
                    relevanceLanguage="en", maxResults=8,
                ).execute()
            except Exception as e:
                _log(f"youtube search '{q}' failed: {e}")
                continue
            for v in sresp.get("items", []):
                sn = v.get("snippet", {}) or {}
                title = clean_title(sn.get("title", ""))
                if not title or _SHORT_RE.search(title.lower()):
                    continue
                if keyword_score(title) < 1:
                    continue
                vid = (v.get("id", {}) or {}).get("videoId", "")
                out.append(TrendingTopic(
                    title=title,
                    channel=sn.get("channelTitle", ""),
                    url=f"https://www.youtube.com/watch?v={vid}" if vid else "",
                    published=sn.get("publishedAt", ""),
                    source="youtube-search",
                    score=10 + keyword_score(title),
                    topic_dict=build_topic_dict(title),
                ))
    except Exception as e:
        _log(f"youtube failed: {e}")
    return out


# ---------------------------------------------------------------------------
# Source: Hacker News
# ---------------------------------------------------------------------------

def _from_hackernews(top_n: int) -> List[TrendingTopic]:
    out = []
    try:
        r = requests.get("https://hacker-news.firebaseio.com/v0/topstories.json",
                         timeout=10, headers={"User-Agent": USER_AGENT})
        r.raise_for_status()
        ids = r.json()[: max(top_n * 2, 20)]
        for sid in ids:
            try:
                it = requests.get(
                    f"https://hacker-news.firebaseio.com/v0/item/{sid}.json",
                    timeout=8, headers={"User-Agent": USER_AGENT}).json()
            except Exception:
                continue
            title = clean_title(it.get("title", ""))
            if not title or _SHORT_RE.search(title.lower()):
                continue
            if keyword_score(title) < 1 and not any(k in title.lower() for k in TECH_KEYWORDS):
                continue
            url = it.get("url", "") or f"https://news.ycombinator.com/item?id={sid}"
            out.append(TrendingTopic(
                title=title,
                channel="Hacker News",
                url=url,
                published="",
                source="hackernews",
                score=12 + keyword_score(title) + min(it.get("score", 0) // 100, 5),
                topic_dict=build_topic_dict(title),
            ))
    except Exception as e:
        _log(f"hackernews failed: {e}")
    return out


# ---------------------------------------------------------------------------
# Source: GitHub (search repos)
# ---------------------------------------------------------------------------

def _from_github(top_n: int) -> List[TrendingTopic]:
    out = []
    try:
        queries = ["security vulnerability", "AI tool", "programming framework"]
        for q in queries:
            r = requests.get(
                "https://api.github.com/search/repositories",
                params={"q": q, "sort": "updated", "order": "desc", "per_page": 6},
                timeout=10, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
            )
            if r.status_code != 200:
                _log(f"github '{q}' status {r.status_code}")
                continue
            for it in r.json().get("items", []):
                title = clean_title(it.get("full_name", "") or it.get("name", ""))
                if not title:
                    continue
                desc = (it.get("description") or "").strip()
                combined = f"{title} {desc}"
                if keyword_score(combined) < 1:
                    continue
                out.append(TrendingTopic(
                    title=f"{title}: {desc}" if desc else title,
                    channel="GitHub",
                    url=it.get("html_url", ""),
                    published=it.get("updated_at", ""),
                    source="github",
                    score=9 + keyword_score(combined),
                    topic_dict=build_topic_dict(title),
                ))
    except Exception as e:
        _log(f"github failed: {e}")
    return out


# ---------------------------------------------------------------------------
# Source: NVD / CVE (recent vulnerabilities)
# ---------------------------------------------------------------------------

def _from_nvd(top_n: int) -> List[TrendingTopic]:
    out = []
    try:
        # Last 7 days of CVEs
        end = datetime.datetime.now(datetime.timezone.utc)
        start = end - datetime.timedelta(days=7)
        params = {
            "pubStartDate": start.strftime("%Y-%m-%dT%H:%M:%S.000"),
            "pubEndDate": end.strftime("%Y-%m-%dT%H:%M:%S.000"),
            "resultsPerPage": min(max(top_n, 10), 20),
        }
        r = requests.get("https://services.nvd.nist.gov/rest/json/cves/2.0",
                         params=params, timeout=15, headers={"User-Agent": USER_AGENT})
        if r.status_code != 200:
            _log(f"nvd status {r.status_code}")
            return out
        data = r.json()
        for cve in data.get("vulnerabilities", []):
            c = cve.get("cve", {}) or {}
            cid = c.get("id", "")
            descs = c.get("descriptions", []) or []
            desc = ""
            for d in descs:
                if d.get("lang") == "en":
                    desc = d.get("value", "")
                    break
            if not desc:
                desc = descs[0].get("value", "") if descs else ""
            title = clean_title(f"{cid}: {desc[:80]}")
            if not title:
                continue
            out.append(TrendingTopic(
                title=title,
                channel="NVD",
                url=f"https://nvd.nist.gov/vuln/detail/{cid}",
                published=c.get("published", ""),
                source="nvd",
                score=14 + keyword_score(desc),
                topic_dict=build_topic_dict(cid),
            ))
    except Exception as e:
        _log(f"nvd failed: {e}")
    return out


# ---------------------------------------------------------------------------
# Source: RSS feeds (best-effort)
# ---------------------------------------------------------------------------

def _from_rss(top_n: int) -> List[TrendingTopic]:
    out = []
    try:
        import feedparser
    except Exception:
        return out
    for name, url in RSS_FEEDS:
        try:
            feed = feedparser.parse(url, request_headers={"User-Agent": USER_AGENT})
        except Exception as e:
            _log(f"rss {name} failed: {e}")
            continue
        if getattr(feed, "bozo", False) and not getattr(feed, "entries", []):
            continue
        for entry in (feed.entries or [])[:6]:
            title = clean_title(getattr(entry, "title", "") or "")
            if not title or _SHORT_RE.search(title.lower()):
                continue
            if keyword_score(title) < 1 and not any(k in title.lower() for k in TECH_KEYWORDS):
                continue
            link = getattr(entry, "link", "") or ""
            published = getattr(entry, "published", "") or getattr(entry, "updated", "") or ""
            out.append(TrendingTopic(
                title=title,
                channel=name,
                url=link,
                published=published,
                source="rss",
                score=11 + keyword_score(title),
                topic_dict=build_topic_dict(title),
            ))
    return out


# ---------------------------------------------------------------------------
# Aggregation, dedup, ranking
# ---------------------------------------------------------------------------

def _dedup(items: List[TrendingTopic]) -> List[TrendingTopic]:
    seen = set()
    out = []
    for it in items:
        key = re.sub(r"[^a-z0-9]+", " ", (it.title or "").lower()).strip()[:60]
        if key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def discover_trending(top_n: int = 12, field: str = "", api_key: str = "",
                      timeout: int = 15) -> List[TrendingTopic]:
    """Aggregate trending topics from all available sources."""
    all_items: List[TrendingTopic] = []

    # Run each source; failures are isolated.
    _log("querying DuckDuckGo news...")
    all_items.extend(_safe(_from_ddgs_news, top_n) or [])
    _log("querying DuckDuckGo text...")
    all_items.extend(_safe(_from_ddgs_text, top_n) or [])
    if api_key:
        _log("querying YouTube...")
        all_items.extend(_safe(_from_youtube, top_n, api_key) or [])
    _log("querying Hacker News...")
    all_items.extend(_safe(_from_hackernews, top_n) or [])
    _log("querying GitHub...")
    all_items.extend(_safe(_from_github, top_n) or [])
    _log("querying NVD/CVE...")
    all_items.extend(_safe(_from_nvd, top_n) or [])
    _log("querying RSS feeds...")
    all_items.extend(_safe(_from_rss, top_n) or [])

    _log(f"collected {len(all_items)} raw items from all sources")

    # Dedup
    items = _dedup(all_items)

    # Field filtering
    if field and field in FIELD_KEYWORDS:
        kw = FIELD_KEYWORDS[field]
        ranked = []
        for it in items:
            text = f"{it.title} {it.channel}".lower()
            hits = sum(1 for k in kw if _kw_match(text, [k]))
            ranked.append((hits, it))
        ranked.sort(key=lambda t: (t[0], t[1].score), reverse=True)
        matched = [it for hits, it in ranked if hits > 0]
        if matched:
            items = matched
        else:
            # No field match: keep general tech items sorted by score.
            items = sorted(items, key=lambda i: i.score, reverse=True)

    # Final ranking: score desc, then published desc.
    items.sort(key=lambda i: (i.score, i.published or ""), reverse=True)
    result = items[:top_n]
    _log(f"returning {len(result)} topics")
    return result
