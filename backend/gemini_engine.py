import json
import os
import ssl
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")

_AI_MEM_CACHE: Dict[str, tuple] = {}
BRIEFING_TTL = 3600   # 60 min shared cache
NEWS_TR_TTL = 1800    # 30 min shared cache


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
            "temperature": 0.65,
            "maxOutputTokens": 1800,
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
            raise ValueError("مفتاح Gemini API غير صالح أو لا يملك الصلاحية. تأكد من نسخه بشكل صحيح من Google AI Studio.") from e
        if e.code == 429:
            raise ValueError("تم تجاوز الحد المجاني المؤقت لمفتاح Gemini API. انتظر دقيقة وحاول مجدداً.") from e
        raise RuntimeError(f"خطأ من Gemini API ({e.code}): {err_body[:200]}") from e

    candidates = body.get("candidates", [])
    if not candidates:
        raise RuntimeError("لم يرجع Gemini استجابة نصية.")
    parts = candidates[0].get("content", {}).get("parts", [])
    return "\n".join(p.get("text", "") for p in parts if p.get("text")).strip()


def _compact_fpl_context(fpl_data: Dict[str, Any]) -> str:
    gw = fpl_data.get("gameweek", {})
    caps = fpl_data.get("captains", [])[:5]
    injs = fpl_data.get("injuries", [])[:10]
    diffs = fpl_data.get("differentials", [])[:5]
    squad = fpl_data.get("experts_squad", {})

    xi_names = []
    for pos in ("GKP", "DEF", "MID", "FWD"):
        for p in squad.get("starting_xi", {}).get(pos, []):
            xi_names.append(f"{p['web_name']} ({p['team_ar']}, £{p['price']}m, توقع {p['projected_score']})")

    lines = [
        f"الجولة المستهدفة: {gw.get('name')} (رقم {gw.get('id')}) | الديدلاين: {gw.get('deadline_time')}",
        "أفضل مرشحي الكابتن:",
        *[f"- {c['web_name']} ({c['team_ar']}): سعر £{c['price']}m، فورمة {c['form']}، توقع {c['projected_score']}، أسباب: {' / '.join(c.get('captain_reasons', []))}" for c in caps],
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
    question: str = "",
) -> Dict[str, Any]:
    key = (api_key or "").strip() or os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise ValueError("الرجاء إدخال مفتاح Gemini API أولاً (مجاني من Google AI Studio) لتفعيل التحليل والترجمة بالذكاء الاصطناعي.")

    if action == "briefing":
        gw_id = fpl_data.get("gameweek", {}).get("id", 0)
        ck = f"briefing_gw{gw_id}_{GEMINI_MODEL}"
        cached = _cache_get(ck, BRIEFING_TTL)
        if cached:
            return {**cached, "cached": True}
        context = _compact_fpl_context(fpl_data)
        prompt = f"""أنت خبير فانتزي الدوري الإنجليزي (FPL) محترف وتتحدث بأسلوب عربي رياضي شيّق ومباشر وواضح.
استند بدقة على البيانات الحية التالية للجولة الحالية فقط ولا تخترع إصابات أو أرقام غير موجودة:

{context}

قدّم "النشرة الذكية للجولة" منظّمة بعناوين واضحة ونقاط مختصرة (بدون استخدام رموز LaTeX مثل $ أو $$، اكتب الأرقام بشكل عادي) تشمل:
1. 👑 قرار الكابتن (الاختيار الآمن + خيار المخاطرة).
2. 🚑 أهم تنبيهات الإصابات والمشاركة قبل الديدلاين.
3. 💎 أفضل 3 لاعبين دفرنشال أو صفقات ذكية للجولة.
4. 🧠 نصيحة تكتيكية سريعة لإدارة التشكيلة والتبديلات هذه الجولة.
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

    if action == "ask":
        q = (question or "").strip()
        if not q:
            raise ValueError("اكتب سؤالك أولاً (مثلاً: هل أكبتن صلاح ولا هالاند؟).")
        context = _compact_fpl_context(fpl_data)
        prompt = f"""أنت مساعد خبير في فانتزي الدوري الإنجليزي (FPL). أجب باللغة العربية بشكل مباشر، عملي، ومختصر بناءً على البيانات الحية التالية:

{context}

سؤال المستخدم:
{q}

أجب بوضوح مع ذكر الأسباب الرقمية (المباراة، الصعوبة، الفورمة، احتمالية اللعب) بدون استخدام رموز LaTeX مثل $ أو $$، واختم بتوصية حاسمة.
"""
        text = _call_gemini_rest(key, prompt)
        return {"action": "ask", "model": GEMINI_MODEL, "text": text}

    raise ValueError(f"عملية غير مدعومة: {action}")
