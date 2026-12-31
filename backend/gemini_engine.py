import difflib
import json
import os
import re
import ssl
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")

_AI_MEM_CACHE: Dict[str, tuple] = {}
BRIEFING_TTL = 3600    # 60 min shared cache
NEWS_TR_TTL = 1800     # 30 min shared cache
EXPERTS_TR_TTL = 1800  # 30 min shared cache

# Popular Arabic player names / nicknames / typos -> English search tokens
ARABIC_ALIASES: Dict[str, str] = {
    "هالاند": "haaland", "هالند": "haaland", "ارلينج": "haaland", "إيرلينغ": "haaland",
    "صلاح": "salah", "مو صلاح": "salah", "محمد صلاح": "salah",
    "بالمر": "palmer", "بالمير": "palmer", "كول بالمر": "palmer",
    "ساكا": "saka", "بوكايو": "saka",
    "فيرتز": "wirtz", "فيرتس": "wirtz", "فلوريان": "wirtz",
    "برونو": "fernandes", "فرنانديز": "fernandes", "فرناندش": "fernandes",
    "ايزاك": "isak", "إيزاك": "isak", "اسحاق": "isak",
    "واتكنز": "watkins", "واتكينز": "watkins",
    "فودين": "foden", "فودن": "foden",
    "سون": "son", "هيونغ": "son",
    "بيدرو": "pedro", "جواو بيدرو": "joao pedro", "جواو": "joao",
    "مارموش": "marmoush", "مرموش": "marmoush",
    "ايكيتيكي": "ekitike", "إيكيتيكي": "ekitike",
    "جيوكيريس": "gyokeres", "غيوكيريس": "gyokeres", "يوكيريس": "gyokeres",
    "رايا": "raya", "اليسون": "alisson", "أليسون": "alisson", "بيكفورد": "pickford",
    "سانتشيز": "sanchez", "سانشيز": "sanchez", "هندرسون": "henderson", "مارتينيز": "martinez",
    "فان دايك": "van dijk", "فاندايك": "van dijk", "ارنولد": "alexander-arnold", "أرنولد": "alexander-arnold",
    "غابرييل": "gabriel", "جابرييل": "gabriel", "غبريال": "gabriel", "ساليبا": "saliba", "تيمبر": "timber",
    "كوكوريا": "cucurella", "بورو": "porro", "غفارديول": "gvardiol", "جفارديول": "gvardiol",
    "اوديغارد": "odegaard", "اوديجارد": "odegaard", "أوديغارد": "odegaard", "رايس": "rice",
    "هافيرتز": "havertz", "تروسارد": "trossard", "مارتينيلي": "martinelli",
    "مبيومو": "mbeumo", "امبيومو": "mbeumo", "مبويمو": "mbeumo",
    "كونيا": "cunha", "كونها": "cunha", "كوينها": "cunha",
    "غوردون": "gordon", "جوردون": "gordon", "بارنز": "barnes", "تونالي": "tonali", "غيمارايش": "guimaraes",
    "بوون": "bowen", "بوين": "bowen", "كودوس": "kudus",
    "رودجرز": "rogers", "روجرز": "rogers", "تيليمانس": "tielemans",
    "سيمنيو": "semenyo", "سيمينيو": "semenyo", "كلويفرت": "kluivert", "ايفانيلسون": "evanilson",
    "ايزي": "eze", "إيزي": "eze", "ماتيتا": "mateta", "مونوز": "munoz", "جويهي": "guehi",
    "وود": "wood", "كريس وود": "wood", "جيبس وايت": "gibbs-white", "ايلانغا": "elanga",
    "سولانكي": "solanke", "ماديسون": "maddison", "كولوسيفسكي": "kulusevski", "جونسون": "johnson",
    "جاكسون": "jackson", "نيتو": "neto", "مادويكي": "madueke", "انزو": "enzo", "إنزو": "enzo", "كايسيدو": "caicedo",
    "جروس": "groß", "غروس": "groß", "ميتوما": "mitoma", "ويلبيك": "welbeck", "دي كويبر": "de cuyper",
    "كالفرت": "calvert-lewin", "لوين": "calvert-lewin",
    "دياز": "diaz", "جاكبو": "gakpo", "خاكبو": "gakpo", "سوبوسلاي": "szoboszlai", "ماك اليستر": "mac allister",
    "دي بروين": "de bruyne", "دوكو": "doku", "سافينيو": "savinho", "برناردو": "bernardo", "شرقي": "cherki", "شيركي": "cherki",
    "اماد": "amad", "أماد": "amad", "ديالو": "amad", "هويلوند": "hojlund", "راشفورد": "rashford", "دالوت": "dalot",
    "روبنسون": "robinson", "خيمينيز": "jimenez", "ايوبي": "iwobi", "سميث رو": "smith rowe",
    "ارسنال": "arsenal", "آرسنال": "arsenal", "ليفربول": "liverpool", "سيتي": "man city",
    "السيتي": "man city", "تشيلسي": "chelsea", "يونايتد": "man utd", "توتنهام": "spurs",
    "نيوكاسل": "newcastle", "فيلا": "aston villa", "برايتون": "brighton", "فولهام": "fulham",
    "بورنموث": "bournemouth", "برينتفورد": "brentford", "ايفرتون": "everton", "إيفرتون": "everton",
    "فورست": "nott'm forest", "بالاس": "crystal palace", "وست هام": "west ham", "ولفرهامبتون": "wolves",
    "ليدز": "leeds", "سندرلاند": "sunderland", "بيرنلي": "burnley", "هال": "hull", "كوفنتري": "coventry",
}

_AR_TO_LAT = {
    "ا": "a", "أ": "a", "إ": "i", "آ": "a", "ب": "b", "ت": "t", "ث": "th", "ج": "g",
    "ح": "h", "خ": "kh", "د": "d", "ذ": "d", "ر": "r", "ز": "z", "س": "s", "ش": "sh",
    "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "ع": "a", "غ": "g", "ف": "f", "ق": "k",
    "ك": "k", "ل": "l", "م": "m", "ن": "n", "ه": "h", "ة": "a", "و": "o", "ي": "i",
    "ى": "a", "ئ": "i", "ؤ": "o", "ء": "",
}


def _norm_ascii(s: str) -> str:
    s = s.lower().strip()
    repl = {"ø": "o", "ö": "o", "ó": "o", "ò": "o", "á": "a", "à": "a", "ä": "a", "ã": "a",
            "é": "e", "è": "e", "ë": "e", "í": "i", "ì": "i", "ú": "u", "ü": "u", "ñ": "n",
            "ç": "c", "ß": "ss", "š": "s", "ž": "z", "č": "c", "ć": "c", "ł": "l"}
    for k, v in repl.items():
        s = s.replace(k, v)
    return re.sub(r"[^a-z0-9\s-]", "", s)


def _ar_to_latin(word: str) -> str:
    return "".join(_AR_TO_LAT.get(ch, ch) for ch in word)


def _find_mentioned_players(question: str, all_players: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Finds players (even misspelled or written in Arabic!) mentioned in the user's question,
    plus top comparable alternatives in the same position & nearby price range.
    """
    if not question or not all_players:
        return [], []

    q_raw = question.strip()
    q_lower = q_raw.lower()
    # Expand known Arabic aliases into English search queries
    expanded_terms: List[str] = []
    for ar_key, en_val in ARABIC_ALIASES.items():
        if ar_key in q_lower:
            expanded_terms.append(en_val)

    # Extract candidate tokens & 2-word phrases (both English and transliterated Arabic)
    stop_words = {
        "هل", "في", "من", "على", "عن", "او", "أو", "ولا", "لا", "ما", "هو", "هي", "مع", "لي", "لك",
        "اعطني", "أعطني", "تحليل", "رايك", "رأيك", "جيب", "اجيب", "أجيب", "اشتري", "أشتري", "ابيع",
        "أبيع", "كابتن", "اكبتن", "أكبتن", "اللاعب", "لاعب", "بديل", "افضل", "أفضل", "الجولة", "الجوله",
        "القادمة", "القادمه", "وش", "ايش", "إيش", "كم", "ليه", "ليش", "تقييم", "احصائيات", "إحصائيات",
        "مباريات", "مبارياته", "فانتزي", "كلين", "شيت", "فري", "هيت", "وايلد", "كارد", "the", "and",
        "for", "should", "buy", "sell", "captain", "who", "best", "player", "stats", "vs",
    }
    raw_words = re.findall(r"[A-Za-zÀ-ÿ\u0600-\u06FF'-]{2,}", q_raw)
    clean_tokens: List[str] = []
    for w in raw_words:
        wl = w.lower()
        if wl in stop_words:
            continue
        # Strip Arabic definite article "ال"
        if len(wl) > 3 and wl.startswith("ال") and re.search(r"[\u0600-\u06FF]", wl):
            wl_no_al = wl[2:]
            if wl_no_al not in stop_words:
                clean_tokens.append(wl_no_al)
        clean_tokens.append(wl)

    # Build normalized English probe strings (including bigrams for 2-word names like Joao Pedro / Van Dijk)
    probes: List[str] = list(expanded_terms)
    for tok in clean_tokens:
        if re.search(r"[\u0600-\u06FF]", tok):
            if tok in ARABIC_ALIASES:
                probes.append(ARABIC_ALIASES[tok])
            else:
                lat = _ar_to_latin(tok)
                if len(lat) >= 3:
                    probes.append(lat)
        elif len(tok) >= 3:
            probes.append(_norm_ascii(tok))

    for i in range(len(clean_tokens) - 1):
        pair = f"{clean_tokens[i]} {clean_tokens[i+1]}"
        if pair in ARABIC_ALIASES:
            probes.append(ARABIC_ALIASES[pair])
        elif not re.search(r"[\u0600-\u06FF]", pair):
            probes.append(_norm_ascii(pair))
        else:
            probes.append(_ar_to_latin(pair))

    probes = list(dict.fromkeys(p.strip() for p in probes if len(p.strip()) >= 3))
    if not probes:
        return [], []

    scored: List[Tuple[float, Dict[str, Any]]] = []
    for p in all_players:
        wn = _norm_ascii(p.get("web_name", ""))
        fn = _norm_ascii(p.get("full_name", ""))
        tn = _norm_ascii(p.get("team_name", ""))
        tar = (p.get("team_ar") or "").lower()
        name_parts = [part for part in re.split(r"[\s-]+", wn + " " + fn) if len(part) >= 3]

        best = 0.0
        # Direct Arabic club match
        if tar and tar in q_lower:
            best = max(best, 0.72 + min(0.15, p.get("rating_10", 0) / 80.0))

        for pr in probes:
            if pr == wn or pr == fn:
                best = max(best, 1.0)
                break
            if pr in name_parts:
                best = max(best, 0.96)
                continue
            if len(pr) >= 4 and (pr in wn or pr in fn):
                best = max(best, 0.90)
                continue
            if pr == tn or (len(pr) >= 4 and pr in tn):
                best = max(best, 0.72 + min(0.15, p.get("rating_10", 0) / 80.0))
                continue
            # Fuzzy match against web_name & last name parts (handles typos like "halnd", "salh", "bruno fernndes"!)
            r_wn = difflib.SequenceMatcher(None, pr, wn).ratio()
            if r_wn >= 0.68:
                best = max(best, r_wn * 0.92)
            for part in name_parts:
                if abs(len(pr) - len(part)) <= 3:
                    r_pt = difflib.SequenceMatcher(None, pr, part).ratio()
                    if r_pt >= 0.70:
                        best = max(best, r_pt * 0.90)

        if best >= 0.64:
            # Slight tie-breaker for higher ownership / total_points so e.g. "Palmer" ranks Cole Palmer above a youth Palmer!
            tie = min(0.08, (p.get("ownership", 0) / 500.0) + (p.get("total_points", 0) / 2500.0))
            scored.append((best + tie, p))

    scored.sort(key=lambda x: x[0], reverse=True)
    matched = [p for _, p in scored[:6]]

    # Also gather top 5 comparable alternatives for the #1 matched player
    alternatives: List[Dict[str, Any]] = []
    if matched:
        primary = matched[0]
        matched_ids = {m["id"] for m in matched}
        alts = [
            p for p in all_players
            if p["id"] not in matched_ids
            and p["pos_id"] == primary["pos_id"]
            and p["play_probability"] >= 75
            and abs(p["price"] - primary["price"]) <= 2.5
        ]
        alts.sort(key=lambda x: (x["rating_10"], x["projected_score"]), reverse=True)
        alternatives = alts[:5]

    return matched, alternatives


def _format_player_dossier(p: Dict[str, Any]) -> str:
    fxs = ", ".join(
        f"GW{f['event']}:{f['opponent_ar']}({'أرض' if f['is_home'] else 'خارج'},صعوبة {f['difficulty']})"
        for f in (p.get("upcoming_fixtures") or [])[:5]
    )
    cs_str = f" | احتمال كلين شيت: {p.get('cs_prob', 0)}%" if p.get("pos_id") in (1, 2) else ""
    news_str = f" | خبر طبي: {p.get('news_ar') or p.get('news')}" if p.get("news") else ""
    pen_str = " | مسدد ركلات جزاء" if p.get("penalties") else ""
    return (
        f"- {p['full_name']} ({p['web_name']}) | النادي: {p['team_ar']} | المركز: {p['pos_ar']} | "
        f"السعر: £{p['price']}m | الملكية: {p['ownership']}% | النقاط: {p['total_points']} | "
        f"الفورمة: {p['form']} | توقع الجولة: {p['projected_score']} | معدل/مباراة: {p['ppg']} | "
        f"أهداف/صناعة: {p['goals']}/{p['assists']} | xGI: {p['xgi']} (xGI/90={p['xgi_per_90']}) | "
        f"دقائق: {p['minutes']} ({p['starts']} أساسي) | احتمال المشاركة: {p['play_probability']}% ({p['play_tag_ar']}){cs_str}{pen_str}{news_str} | "
        f"التقييم: {p.get('rating_10')}/10 ({p.get('verdict_ar')}) | "
        f"المباريات الـ5 القادمة: [{fxs}]"
    )


def _cache_get(cache_key: str, ttl: int) -> Optional[Dict[str, Any]]:
    now = time.time()
    if cache_key in _AI_MEM_CACHE:
        ts, val = _AI_MEM_CACHE[cache_key]
        if now - ts < ttl:
            return val
    try:
        fp = Path(tempfile.gettempdir()) / f"fpl_ai_{cache_key}.json"
        if fp.is_file() and (now - fp.stat().st_mtime) < ttl:
            val = json.loads(fp.read_text(encoding="utf-8"))
            _AI_MEM_CACHE[cache_key] = (fp.stat().st_mtime, val)
            return val
    except Exception:
        pass
    return None


def _cache_set(cache_key: str, val: Dict[str, Any]) -> None:
    now = time.time()
    _AI_MEM_CACHE[cache_key] = (now, val)
    try:
        fp = Path(tempfile.gettempdir()) / f"fpl_ai_{cache_key}.json"
        fp.write_text(json.dumps(val, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _call_gemini_rest(api_key: str, prompt: str, model: str = GEMINI_MODEL) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.55,
            "maxOutputTokens": 2000,
        },
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=35, context=ctx) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        if e.code in (400, 401, 403):
            raise ValueError("تعذّر التحقق من مفتاح Gemini API في السيرفر.") from e
        if e.code == 429:
            raise ValueError("ضغط مؤقت على خدمة الذكاء الاصطناعي. انتظر ثواني وحاول مرة ثانية.") from e
        raise RuntimeError(f"خطأ من Gemini API ({e.code}): {err_body[:200]}") from e

    candidates = body.get("candidates", [])
    if not candidates:
        raise RuntimeError("لم يرجع Gemini استجابة نصية.")
    parts = candidates[0].get("content", {}).get("parts", [])
    return "\n".join(p.get("text", "") for p in parts if p.get("text")).strip()


def _compact_fpl_context(fpl_data: Dict[str, Any]) -> str:
    gw = fpl_data.get("gameweek", {})
    caps = fpl_data.get("captains", [])[:6]
    injs = fpl_data.get("injuries", [])[:12]
    diffs = fpl_data.get("differentials", [])[:6]
    cs_teams = (fpl_data.get("clean_sheet_teams") or [])[:6]
    cs_players = (fpl_data.get("clean_sheet_players") or [])[:6]
    squads = fpl_data.get("squads") or {}
    squad = squads.get("experts") or fpl_data.get("experts_squad", {})

    xi_names = []
    for pos in ("GKP", "DEF", "MID", "FWD"):
        for p in squad.get("starting_xi", {}).get(pos, []):
            xi_names.append(f"{p['web_name']} ({p['team_ar']}, £{p['price']}m, توقع {p['projected_score']})")

    lines = [
        f"الجولة المستهدفة: {gw.get('name')} (رقم {gw.get('id')}) | الديدلاين: {gw.get('deadline_time')}",
        "أفضل مرشحي الكابتن:",
        *[f"- {c['web_name']} ({c['team_ar']}): سعر £{c['price']}m، فورمة {c['form']}، توقع {c['projected_score']}، أسباب: {' / '.join(c.get('captain_reasons', []))}" for c in caps],
        "أعلى فرق احتمالاً للكلين شيت في الجولة:",
        *[f"- {t['ar_name']} ضد {t['opponent_ar']} ({'أرضه' if t['is_home'] else 'خارج'}): احتمال كلين شيت {t['cs_prob']}%" for t in cs_teams],
        "أفضل لاعبي الكلين شيت (حراس ومدافعين):",
        *[f"- {p['web_name']} ({p['team_ar']}, {p['pos_ar']}, £{p['price']}m): كلين شيت {p['cs_prob']}%، توقع {p['projected_score']}" for p in cs_players],
        "أبرز الإصابات والشكوك (الأعلى ملكية):",
        *[f"- {p['web_name']} ({p['team_ar']}، ملكية {p['ownership']}%): {p['status_ar']} ({p['chance_of_playing']}%) - {p['news']}" for p in injs],
        "أفضل الدفرنشال (<10% ملكية):",
        *[f"- {d['web_name']} ({d['team_ar']}): سعر £{d['price']}m، ملكية {d['ownership']}%، توقع {d['projected_score']}" for d in diffs],
        f"تشكيلة الخبراء ({squad.get('formation')}): " + "، ".join(xi_names),
    ]
    return "\n".join(lines)


def run_ai_action(
    action: str,
    api_key: Optional[str],
    fpl_data: Dict[str, Any],
    news_data: Optional[Dict[str, Any]] = None,
    experts_data: Optional[Dict[str, Any]] = None,
    question: str = "",
    history: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    key = (api_key or "").strip() or os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise ValueError("خدمة الذكاء الاصطناعي غير مفعّلة حالياً على السيرفر.")

    if action == "briefing":
        gw_id = fpl_data.get("gameweek", {}).get("id", 0)
        ck = f"briefing_gw{gw_id}_{GEMINI_MODEL}_v2"
        cached = _cache_get(ck, BRIEFING_TTL)
        if cached:
            return {**cached, "cached": True}
        context = _compact_fpl_context(fpl_data)
        prompt = f"""أنت خبير فانتزي الدوري الإنجليزي (FPL) محترف وتتحدث بأسلوب عربي رياضي حاد ومباشر وممتع.
استند بدقة على البيانات الحية التالية للجولة الحالية فقط ولا تخترع أرقاماً غير موجودة:

{context}

قدّم "النشرة الذكية للجولة" منظّمة بعناوين واضحة ونقاط مختصرة (بدون رموز LaTeX مثل $ أو $$) تشمل:
### 👑 قرار الكابتن (الآمن + خيار المخاطرة)
### 🛡️ أفضل فرص الكلين شيت للجولة
### 🚑 أهم تنبيهات الإصابات والمشاركة قبل الديدلاين
### 💎 أفضل 3 لاعبين دفرنشال أو صفقات ذكية
### 🧠 الخلاصة التكتيكية للجولة
"""
        text = _call_gemini_rest(key, prompt)
        res = {"action": "briefing", "model": GEMINI_MODEL, "text": text}
        _cache_set(ck, res)
        return res

    if action == "translate_news":
        articles: List[Dict[str, Any]] = (news_data or {}).get("articles", [])[:12]
        if not articles:
            raise ValueError("لا توجد أخبار حالياً للترجمة.")
        sig = str(abs(hash("".join(a["title"][:20] for a in articles[:5]))))[:10]
        ck = f"news_{sig}_{GEMINI_MODEL}"
        cached = _cache_get(ck, NEWS_TR_TTL)
        if cached:
            return {**cached, "cached": True}
        items_txt = "\n".join(
            f"{idx+1}. [{a['source']}] {a['title']} — {a['summary']}"
            for idx, a in enumerate(articles)
        )
        prompt = f"""أنت محرر رياضي متخصص في الدوري الإنجليزي وفانتزي البريميرليغ (FPL).
ترجم ولخّص الأخبار التالية إلى العربية بأسلوب سريع وواضح، وأضف لكل خبر سطراً قصيراً عن "تأثيره على الفانتزي" إذا كان مؤثراً.
أرجع النتيجة بصيغة JSON array فقط بدون أي نص خارجي أو markdown code fences، بالشكل التالي:
[
  {{"index": 1, "title_ar": "...", "summary_ar": "...", "fpl_impact": "..."}}
]

الأخبار:
{items_txt}
"""
        raw = _call_gemini_rest(key, prompt)
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.split("\n", 1)[-1]
            if cleaned.endswith("```"):
                cleaned = cleaned[:-3]
            cleaned = cleaned.strip()
        try:
            parsed = json.loads(cleaned)
        except Exception:
            return {"action": "translate_news", "model": GEMINI_MODEL, "text": raw, "items": []}
        res = {"action": "translate_news", "model": GEMINI_MODEL, "items": parsed}
        _cache_set(ck, res)
        return res

    if action == "translate_experts":
        articles = (experts_data or {}).get("articles", [])[:12]
        if not articles:
            raise ValueError("لا توجد مقالات خبراء حالياً للترجمة.")
        sig = str(abs(hash("".join(a["title"][:20] for a in articles[:5]))))[:10]
        ck = f"experts_{sig}_{GEMINI_MODEL}"
        cached = _cache_get(ck, EXPERTS_TR_TTL)
        if cached:
            return {**cached, "cached": True}
        items_txt = "\n".join(
            f"{idx+1}. [{a['source']} - {a['author']}] {a['title']} — {a['summary']}"
            for idx, a in enumerate(articles)
        )
        prompt = f"""أنت محلل فانتزي عربي. لخّص وترجم آراء ومقالات خبراء الفانتزي التالية إلى العربية بأسلوب واضح وجذاب، واذكر خلاصة رأي الخبير في سطر قصير.
أرجع النتيجة بصيغة JSON array فقط بدون أي نص خارجي أو markdown code fences:
[
  {{"index": 1, "title_ar": "...", "summary_ar": "...", "takeaway": "..."}}
]

مقالات الخبراء:
{items_txt}
"""
        raw = _call_gemini_rest(key, prompt)
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.split("\n", 1)[-1]
            if cleaned.endswith("```"):
                cleaned = cleaned[:-3]
            cleaned = cleaned.strip()
        try:
            parsed = json.loads(cleaned)
        except Exception:
            return {"action": "translate_experts", "model": GEMINI_MODEL, "text": raw, "items": []}
        res = {"action": "translate_experts", "model": GEMINI_MODEL, "items": parsed}
        _cache_set(ck, res)
        return res

    if action == "ask":
        q = (question or "").strip()
        if not q:
            raise ValueError("اكتب سؤالك أو اسم أي لاعب (حتى لو بالعربي أو فيه خطأ إملائي) وسأحلله لك فوراً!")

        all_players = fpl_data.get("all_players") or []
        # Also include last user turn text when searching players for follow-ups
        search_text = q
        if history:
            recent_user = " ".join(m.get("text", "") for m in history[-3:] if m.get("role") == "user")
            if len(q) < 40:
                search_text = f"{q} {recent_user}"

        matched, alternatives = _find_mentioned_players(search_text, all_players)
        base_context = _compact_fpl_context(fpl_data)

        player_block = ""
        if matched:
            player_block += "\n\n🎯 بيانات اللاعبين المطابقين لسؤال المستخدم (من قاعدة بيانات كل الـ 695 لاعب الحية):\n"
            player_block += "\n".join(_format_player_dossier(p) for p in matched)
        if alternatives:
            player_block += "\n\n🔁 أفضل 5 بدائل مقترحة في نفس المركز وبسعر قريب:\n"
            player_block += "\n".join(_format_player_dossier(p) for p in alternatives)

        hist_block = ""
        if history:
            trimmed = history[-4:]
            hist_block = "\n\nسياق المحادثة السابقة:\n" + "\n".join(
                f"{'المستخدم' if h.get('role') == 'user' else 'الخبير'}: {h.get('text', '')[:300]}"
                for h in trimmed
            )

        prompt = f"""أنت أذكى خبير فانتزي الدوري الإنجليزي (FPL) بالعربي — ذكي جداً، حاسم، وتفهم قصد المستخدم حتى لو كتب اسم اللاعب بالعربي أو بأخطاء إملائية (مثلاً: هالند، بالمير، فيرتس، halnd، salh).

قواعد إجابتك:
1. إذا كتب المستخدم اسم لاعب (ولو بخطأ إملائي) أو سأل عن لاعب معين، استخرج بياناته الحية بدقة من القسم 🎯 أدناه، وابدأ بذكر اسمه الصحيح وناديه وسعره وتقييمه من 10.
2. اعرض تحليلاً منظماً ومختصراً يشمل: أرقامه الحالية (النقاط، الفورمة، xGI، الدقائق، الجاهزية)، جدول مبارياته القادمة، مقارنة سريعة ببديل أو اثنين إذا كان غير مناسب، واختم دائماً بقرار واضح: **✅ القرار النهائي: جيبه / احتفظ به / بيعه / كبتنه**.
3. استند فقط على الأرقام الحية المزوّدة أدناه ولا تخترع إحصائيات أو إصابات.
4. لا تستخدم رموز LaTeX مثل $ أو $$ أبداً. استخدم عناوين ### ونقاط - واضحة.

البيانات الحية للجولة:
{base_context}{player_block}{hist_block}

سؤال المستخدم الحالي:
{q}
"""
        text = _call_gemini_rest(key, prompt)
        return {
            "action": "ask",
            "model": GEMINI_MODEL,
            "text": text,
            "matched_players": [
                {"id": p["id"], "web_name": p["web_name"], "team_ar": p["team_ar"], "rating_10": p.get("rating_10")}
                for p in matched[:3]
            ],
        }

    raise ValueError(f"عملية غير مدعومة: {action}")
