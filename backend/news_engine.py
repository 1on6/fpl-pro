import concurrent.futures
import email.utils
import html
import re
import ssl
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

_NEWS_CACHE: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
NEWS_TTL_SECONDS = 600  # 10 minutes

RSS_SOURCES = [
    {
        "name": "BBC Sport",
        "name_ar": "بي بي سي سبورت",
        "url": "https://feeds.bbci.co.uk/sport/football/premier-league/rss.xml",
        "category": "الدوري الإنجليزي",
    },
    {
        "name": "The Guardian PL",
        "name_ar": "الغارديان",
        "url": "https://www.theguardian.com/football/premierleague/rss",
        "category": "الدوري الإنجليزي",
    },
    {
        "name": "Sky Sports PL",
        "name_ar": "سكاي سبورتس",
        "url": "https://www.skysports.com/rss/12040",
        "category": "أخبار عاجلة",
        "filter_pl": True,
    },
    {
        "name": "Fantasy Football Scout",
        "name_ar": "فانتزي سكاوت",
        "url": "https://www.fantasyfootballscout.co.uk/feed/",
        "category": "فانتزي",
    },
]

PL_FILTER_TERMS = [
    "premier league", "fpl", "fantasy", "arsenal", "aston villa", "bournemouth",
    "brentford", "brighton", "burnley", "chelsea", "crystal palace", "everton",
    "fulham", "ipswich", "leeds", "leicester", "liverpool", "man city",
    "manchester city", "man utd", "manchester united", "newcastle", "forest",
    "southampton", "spurs", "tottenham", "sunderland", "west ham", "wolves",
    "wolverhampton", "haaland", "salah", "palmer", "saka", "isak", "watkins",
    "guardiola", "arteta", "slot", "amorim", "maresca", "emery", "howe",
]

TAG_KEYWORDS = [
    ("إصابات", ["injury", "injured", "hamstring", "knee", "ankle", "fit", "fitness", "doubt", "ruled out", "sidelined", "surgery", "scan", "return", "suspended", "ban"]),
    ("فانتزي", ["fpl", "fantasy", "captain", "wildcard", "scout", "gameweek", "gw", "differential", "bench boost", "free hit", "triple captain"]),
    ("مؤتمرات صحفية", ["press conference", "boss", "manager", "arteta", "slot", "guardiola", "maresca", "amorim", "howe", "emery", "team news", "line-up", "lineup", "predicted xi"]),
    ("انتقالات", ["transfer", "sign", "signing", "deal", "bid", "loan", "contract", "window"]),
]


def _clean_html(text: str) -> str:
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:260] + ("..." if len(text) > 260 else "")


def _detect_tag(title: str, summary: str, default_cat: str) -> str:
    blob = f"{title} {summary}".lower()
    for tag, kws in TAG_KEYWORDS:
        if any(kw in blob for kw in kws):
            return tag
    return default_cat


def _parse_pubdate(raw: str) -> float:
    if not raw:
        return 0.0
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return dt.timestamp()
        except Exception:
            return 0.0


def _extract_image(item: ET.Element) -> str:
    for child in item:
        tag = child.tag.lower()
        if tag.endswith("thumbnail") or tag.endswith("content"):
            url = child.attrib.get("url", "")
            if url and any(ext in url.lower() for ext in (".jpg", ".jpeg", ".png", ".webp")) or "ichef.bbci.co.uk" in url or "guim.co.uk" in url:
                return url
        if tag.endswith("enclosure"):
            t = child.attrib.get("type", "")
            if t.startswith("image/"):
                return child.attrib.get("url", "")
    return ""


def _fetch_single_feed(source: Dict[str, str]) -> List[Dict[str, Any]]:
    req = urllib.request.Request(
        source["url"],
        headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/xml, text/xml"},
    )
    ctx = ssl.create_default_context()
    items_out: List[Dict[str, Any]] = []
    try:
        with urllib.request.urlopen(req, timeout=12, context=ctx) as resp:
            xml_bytes = resp.read()
        root = ET.fromstring(xml_bytes)
        items = root.findall(".//item")[:14]
        for it in items:
            title = _clean_html(it.findtext("title") or "")
            link = (it.findtext("link") or "").strip()
            desc = _clean_html(it.findtext("description") or "")
            pub = (it.findtext("pubDate") or "").strip()
            if not title or not link:
                continue
            if source.get("filter_pl"):
                blob = f"{title} {desc}".lower()
                if not any(term in blob for term in PL_FILTER_TERMS):
                    continue
            ts = _parse_pubdate(pub)
            tag = _detect_tag(title, desc, source["category"])
            items_out.append({
                "title": title,
                "summary": desc,
                "link": link,
                "source": source["name"],
                "source_ar": source["name_ar"],
                "tag": tag,
                "image": _extract_image(it),
                "published_at": datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if ts > 0 else "",
                "timestamp": ts,
            })
    except Exception:
        return []
    return items_out


def get_pl_news(force_refresh: bool = False) -> Dict[str, Any]:
    global _NEWS_CACHE
    now = time.time()
    if not force_refresh and _NEWS_CACHE[1] and (now - _NEWS_CACHE[0] < NEWS_TTL_SECONDS):
        return {
            "updated_at": datetime.fromtimestamp(_NEWS_CACHE[0], tz=timezone.utc).isoformat(),
            "count": len(_NEWS_CACHE[1]),
            "articles": _NEWS_CACHE[1],
        }

    all_articles: List[Dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(RSS_SOURCES)) as ex:
        futures = [ex.submit(_fetch_single_feed, src) for src in RSS_SOURCES]
        for fut in concurrent.futures.as_completed(futures):
            try:
                all_articles.extend(fut.result())
            except Exception:
                pass

    # Deduplicate by normalized title
    seen = set()
    unique: List[Dict[str, Any]] = []
    all_articles.sort(key=lambda x: x["timestamp"], reverse=True)
    for art in all_articles:
        key = re.sub(r"\W+", "", art["title"].lower())[:55]
        if key not in seen:
            seen.add(key)
            unique.append(art)

    if unique:
        _NEWS_CACHE = (now, unique[:40])
    elif _NEWS_CACHE[1]:
        unique = _NEWS_CACHE[1]

    return {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(unique[:40]),
        "articles": unique[:40],
    }
