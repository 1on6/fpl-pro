import concurrent.futures
import email.utils
import html
import json
import re
import ssl
import time
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
FPL_BASE = "https://fantasy.premierleague.com/api"

_EXPERTS_CACHE: Tuple[float, Dict[str, Any]] = (0.0, {})
EXPERTS_TTL = 900  # 15 minutes

EXPERT_FEEDS = [
    {
        "source": "Fantasy Football Scout",
        "source_ar": "فانتزي فوتبول سكاوت",
        "badge": "FFS",
        "url": "https://www.fantasyfootballscout.co.uk/feed/",
        "tier": "خبير عالمي",
    },
    {
        "source": "AllAboutFPL",
        "source_ar": "أول أباوت فانتزي",
        "badge": "AAFPL",
        "url": "https://allaboutfpl.com/feed/",
        "tier": "محلل فانتزي",
    },
    {
        "source": "FPL Tips",
        "source_ar": "إف بي إل تيبس",
        "badge": "TIPS",
        "url": "https://www.fpltips.com/feed/",
        "tier": "خبير تكتيكي",
    },
]

TOPIC_RULES = [
    ("كبتنة", ["captain", "armband", "triple captain", "tc"]),
    ("تشكيلة الخبراء", ["scout picks", "scout selection", "wildcard", "free hit", "team reveal", "best xi", "bus team"]),
    ("إصابات ومؤتمرات", ["injury", "press conference", "team news", "ban", "doubt", "fitness", "predicted line"]),
    ("كلين شيت ودفاع", ["clean sheet", "defender", "goalkeeper", "defence", "defense", "keepers"]),
    ("دفرنشال وصفقات", ["differential", "buy", "sell", "transfer", "punt", "watchlist", "targets"]),
]


def _clean(text: str, limit: int = 240) -> str:
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit] + ("..." if len(text) > limit else "")


def _detect_topic(title: str, summary: str) -> str:
    blob = f"{title} {summary}".lower()
    for label, kws in TOPIC_RULES:
        if any(kw in blob for kw in kws):
            return label
    return "تحليل الجولة"


def _parse_ts(raw: str) -> float:
    if not raw:
        return 0.0
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return 0.0


def _fetch_expert_feed(src: Dict[str, str]) -> List[Dict[str, Any]]:
    req = urllib.request.Request(
        src["url"],
        headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/xml, text/xml"},
    )
    ctx = ssl.create_default_context()
    out: List[Dict[str, Any]] = []
    try:
        with urllib.request.urlopen(req, timeout=12, context=ctx) as resp:
            raw = resp.read()
        root = ET.fromstring(raw)
        for it in root.findall(".//item")[:10]:
            title = _clean(it.findtext("title") or "", 180)
            link = (it.findtext("link") or "").strip()
            desc = _clean(it.findtext("description") or "", 240)
            pub = (it.findtext("pubDate") or "").strip()
            author = ""
            for child in it:
                if child.tag.lower().endswith("creator") or child.tag.lower() == "author":
                    author = _clean(child.text or "", 60)
                    if author:
                        break
            if not title or not link:
                continue
            ts = _parse_ts(pub)
            out.append({
                "title": title,
                "summary": desc,
                "link": link,
                "author": author or src["source"],
                "source": src["source"],
                "source_ar": src["source_ar"],
                "badge": src["badge"],
                "tier": src["tier"],
                "topic": _detect_topic(title, desc),
                "published_at": datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if ts > 0 else "",
                "timestamp": ts,
            })
    except Exception:
        return []
    return out


def _fetch_json_url(url: str, timeout: int = 10) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _fetch_world_top_managers(players_by_id: Dict[int, Dict[str, Any]], current_gw: int) -> Dict[str, Any]:
    """
    Fetches the real live Top 10 World Overall Managers from FPL League 314
    and inspects their real GW picks & captains!
    """
    managers: List[Dict[str, Any]] = []
    cap_counter: Counter = Counter()
    pick_counter: Counter = Counter()

    try:
        league = _fetch_json_url(f"{FPL_BASE}/leagues-classic/314/standings/", timeout=10)
        results = (league.get("standings") or {}).get("results") or []
        top10 = results[:10]
    except Exception:
        return {"managers": [], "top_captains": [], "most_owned": []}

    gw = max(1, current_gw)

    def fetch_picks(mgr: Dict[str, Any]) -> Dict[str, Any]:
        entry_id = mgr.get("entry")
        cap_name = ""
        cap_id = None
        chip = ""
        picks_ids: List[int] = []
        try:
            pdata = _fetch_json_url(f"{FPL_BASE}/entry/{entry_id}/event/{gw}/picks/", timeout=8)
            chip = pdata.get("active_chip") or ""
            for pk in pdata.get("picks") or []:
                el_id = pk.get("element")
                if el_id:
                    picks_ids.append(el_id)
                if pk.get("is_captain") and el_id:
                    cap_id = el_id
                    pl = players_by_id.get(el_id)
                    cap_name = pl["web_name"] if pl else str(el_id)
        except Exception:
            pass
        return {
            "rank": mgr.get("rank"),
            "entry_id": entry_id,
            "manager_name": mgr.get("player_name", ""),
            "team_name": mgr.get("entry_name", ""),
            "total_points": mgr.get("total", 0),
            "event_points": mgr.get("event_total", 0),
            "captain_id": cap_id,
            "captain_name": cap_name,
            "active_chip": chip,
            "picks_ids": picks_ids,
        }

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(fetch_picks, m) for m in top10]
        for f in concurrent.futures.as_completed(futs):
            try:
                res = f.result()
                managers.append(res)
                if res["captain_id"]:
                    cap_counter[res["captain_id"]] += 1
                for pid in res["picks_ids"]:
                    pick_counter[pid] += 1
            except Exception:
                pass

    managers.sort(key=lambda x: x.get("rank") or 99)
    # Strip picks_ids to keep JSON compact
    for m in managers:
        m.pop("picks_ids", None)

    top_captains = []
    for pid, cnt in cap_counter.most_common(5):
        pl = players_by_id.get(pid)
        if pl:
            top_captains.append({
                "id": pid,
                "web_name": pl["web_name"],
                "team_ar": pl["team_ar"],
                "code": pl.get("code"),
                "team_code": pl.get("team_code"),
                "pos_id": pl.get("pos_id"),
                "count": cnt,
                "pct": int(round(cnt / max(1, len(managers)) * 100)),
            })

    most_owned = []
    for pid, cnt in pick_counter.most_common(12):
        pl = players_by_id.get(pid)
        if pl:
            most_owned.append({
                "id": pid,
                "web_name": pl["web_name"],
                "team_ar": pl["team_ar"],
                "pos_ar": pl["pos_ar"],
                "pos_id": pl.get("pos_id"),
                "price": pl["price"],
                "code": pl.get("code"),
                "team_code": pl.get("team_code"),
                "count": cnt,
                "pct": int(round(cnt / max(1, len(managers)) * 100)),
            })

    return {
        "gw": gw,
        "managers": managers,
        "top_captains": top_captains,
        "most_owned": most_owned,
    }


def get_real_experts(fpl_data: Dict[str, Any], force_refresh: bool = False) -> Dict[str, Any]:
    global _EXPERTS_CACHE
    now = time.time()
    if not force_refresh and _EXPERTS_CACHE[1] and (now - _EXPERTS_CACHE[0] < EXPERTS_TTL):
        return _EXPERTS_CACHE[1]

    players_by_id = {p["id"]: p for p in (fpl_data.get("all_players") or [])}
    gw_info = fpl_data.get("gameweek") or {}
    current_gw = gw_info.get("current_gw_id") or gw_info.get("id") or 1

    articles: List[Dict[str, Any]] = []
    world_top: Dict[str, Any] = {"gw": current_gw, "managers": [], "top_captains": [], "most_owned": []}

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
        feed_futs = [ex.submit(_fetch_expert_feed, src) for src in EXPERT_FEEDS]
        world_fut = ex.submit(_fetch_world_top_managers, players_by_id, current_gw)
        for fut in concurrent.futures.as_completed(feed_futs):
            try:
                articles.extend(fut.result())
            except Exception:
                pass
        try:
            world_top = world_fut.result()
        except Exception:
            pass

    # Deduplicate articles by title
    seen = set()
    unique_articles = []
    articles.sort(key=lambda x: x["timestamp"], reverse=True)
    for a in articles:
        k = re.sub(r"\W+", "", a["title"].lower())[:50]
        if k not in seen:
            seen.add(k)
            unique_articles.append(a)

    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "world_top": world_top,
        "articles": unique_articles[:24],
    }
    if unique_articles or world_top.get("managers"):
        _EXPERTS_CACHE = (now, payload)
    return payload
