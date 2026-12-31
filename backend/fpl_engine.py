import json
import math
import os
import re
import ssl
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

FPL_BASE = "https://fantasy.premierleague.com/api"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

# In-memory cache: {key: (timestamp, data)}
_CACHE: Dict[str, Tuple[float, Any]] = {}
CACHE_TTL_SECONDS = 300  # 5 minutes live refresh

TEAM_ARABIC_NAMES = {
    "Arsenal": "آرسنال",
    "Aston Villa": "أستون فيلا",
    "Bournemouth": "بورنموث",
    "Brentford": "برينتفورد",
    "Brighton": "برايتون",
    "Burnley": "بيرنلي",
    "Chelsea": "تشيلسي",
    "Crystal Palace": "كريستال بالاس",
    "Everton": "إيفرتون",
    "Fulham": "فولهام",
    "Ipswich": "إبسويتش تاون",
    "Leeds": "ليدز يونايتد",
    "Leicester": "ليستر سيتي",
    "Liverpool": "ليفربول",
    "Luton": "لوتون تاون",
    "Man City": "مانشستر سيتي",
    "Man Utd": "مانشستر يونايتد",
    "Newcastle": "نيوكاسل",
    "Nott'm Forest": "نوتنغهام فورست",
    "Sheffield Utd": "شيفيلد يونايتد",
    "Southampton": "ساوثهامبتون",
    "Spurs": "توتنهام",
    "Sunderland": "سندرلاند",
    "West Ham": "وست هام",
    "Wolves": "وولفرهامبتون",
    "Middlesbrough": "ميدلزبره",
    "Coventry": "كوفنتري سيتي",
    "Coventry City": "كوفنتري سيتي",
    "Hull": "هال سيتي",
    "Hull City": "هال سيتي",
    "West Brom": "وست بروميتش",
    "Norwich": "نورويتش سيتي",
    "Watford": "واتفورد",
}

POS_MAP = {
    1: {"code": "GKP", "ar": "حارس", "ar_plural": "الحراس"},
    2: {"code": "DEF", "ar": "مدافع", "ar_plural": "الدفاع"},
    3: {"code": "MID", "ar": "وسط", "ar_plural": "الوسط"},
    4: {"code": "FWD", "ar": "مهاجم", "ar_plural": "الهجوم"},
}

STATUS_MAP = {
    "a": {"ar": "جاهز", "level": "fit"},
    "d": {"ar": "مشكوك بمشاركته", "level": "doubt"},
    "i": {"ar": "مصاب", "level": "injured"},
    "s": {"ar": "موقوف", "level": "suspended"},
    "u": {"ar": "غير متاح", "level": "unavailable"},
    "n": {"ar": "غير مؤهل", "level": "unavailable"},
}

INJURY_TRANSLATIONS = [
    ("Hamstring injury", "إصابة في العضلة الخلفية"),
    ("Knee injury", "إصابة في الركبة"),
    ("Ankle injury", "إصابة في الكاحل"),
    ("Calf injury", "إصابة في عضلة السمانة"),
    ("Groin injury", "إصابة في الفخذ / المغبن"),
    ("Thigh injury", "إصابة في الفخذ"),
    ("Muscle injury", "إصابة عضلية"),
    ("Foot injury", "إصابة في القدم"),
    ("Back injury", "إصابة في الظهر"),
    ("Shoulder injury", "إصابة في الكتف"),
    ("Hip injury", "إصابة في الورك"),
    ("Head injury", "إصابة في الرأس"),
    ("Achilles injury", "إصابة في وتر العرقوب"),
    ("ACL", "الرباط الصليبي"),
    ("Concussion", "ارتجاج"),
    ("Illness", "وعكة صحية / مرض"),
    ("Knock", "كدمة خفيفة"),
    ("Lack of match fitness", "نقص اللياقة البدنية"),
    ("Personal reasons", "أسباب شخصية"),
    ("Suspended until", "موقوف حتى"),
    ("Suspended", "موقوف"),
    ("Red card", "بطاقة حمراء"),
    ("Yellow cards", "تراكم البطاقات الصفراء"),
    ("Loan", "معار / لا يحق له مواجهة ناديه"),
    ("Ineligible to face parent club", "غير مؤهل لمواجهة ناديه الأم"),
    ("Unknown return date", "موعد العودة غير محدد"),
    ("Expected back", "العودة المتوقعة"),
    ("chance of playing", "احتمالية المشاركة"),
    ("Has joined", "انتقل إلى"),
    ("Left the club", "غادر النادي"),
    ("On loan", "معار"),
]


def _f(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or val == "":
            return default
        return float(val)
    except (ValueError, TypeError):
        return default


def _i(val: Any, default: int = 0) -> int:
    try:
        if val is None or val == "":
            return default
        return int(float(val))
    except (ValueError, TypeError):
        return default


def _translate_news_ar(news: str) -> str:
    if not news:
        return ""
    text = news
    for en, ar in INJURY_TRANSLATIONS:
        text = re.sub(re.escape(en), ar, text, flags=re.IGNORECASE)
    return text


def _fetch_json(path: str, ttl: int = CACHE_TTL_SECONDS, force_refresh: bool = False) -> Any:
    now = time.time()
    if not force_refresh and path in _CACHE:
        ts, data = _CACHE[path]
        if now - ts < ttl:
            return data

    url = f"{FPL_BASE}/{path.lstrip('/')}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        },
    )
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=18, context=ctx) as resp:
            raw = resp.read().decode("utf-8")
            data = json.loads(raw)
            _CACHE[path] = (now, data)
            return data
    except Exception as exc:
        # Return stale cache if available
        if path in _CACHE:
            return _CACHE[path][1]
        raise RuntimeError(f"فشل جلب البيانات من FPL API ({path}): {exc}") from exc


def _build_team_fixtures_map(fixtures: List[Dict[str, Any]], teams_by_id: Dict[int, Dict[str, Any]], target_gw: int) -> Dict[int, List[Dict[str, Any]]]:
    """Map team_id -> upcoming fixtures for [target_gw .. target_gw+4]."""
    result: Dict[int, List[Dict[str, Any]]] = {tid: [] for tid in teams_by_id}
    for fx in fixtures:
        ev = fx.get("event")
        if ev is None:
            continue
        if target_gw <= ev <= target_gw + 4:
            th = fx["team_h"]
            ta = fx["team_a"]
            if th in result and ta in teams_by_id:
                opp = teams_by_id[ta]
                result[th].append({
                    "event": ev,
                    "opponent_id": ta,
                    "opponent_short": opp["short_name"],
                    "opponent_name": opp["name"],
                    "opponent_ar": opp["ar_name"],
                    "is_home": True,
                    "difficulty": fx.get("team_h_difficulty", 3),
                    "kickoff_time": fx.get("kickoff_time"),
                })
            if ta in result and th in teams_by_id:
                opp = teams_by_id[th]
                result[ta].append({
                    "event": ev,
                    "opponent_id": th,
                    "opponent_short": opp["short_name"],
                    "opponent_name": opp["name"],
                    "opponent_ar": opp["ar_name"],
                    "is_home": False,
                    "difficulty": fx.get("team_a_difficulty", 3),
                    "kickoff_time": fx.get("kickoff_time"),
                })
    for tid in result:
        result[tid].sort(key=lambda x: (x["event"], x.get("kickoff_time") or ""))
    return result


def _estimate_playing_probability(el: Dict[str, Any], finished_gws: int) -> Tuple[int, str, str]:
    """
    Returns (likelihood_pct, tag_ar, reliability_level)
    Combines official chance_of_playing_next_round + starts/minutes regularity.
    """
    status = el.get("status", "a")
    chance = el.get("chance_of_playing_next_round")
    minutes = _i(el.get("minutes"))
    starts = _i(el.get("starts"))
    gws_played = max(1, finished_gws)

    if status in ("i", "s", "u", "n"):
        official_pct = 0 if chance is None else _i(chance)
        if official_pct == 0:
            return 0, "خارج الحسابات", "out"
        return official_pct, f"احتمال ضعيف ({official_pct}%)", "risk"

    official_pct = 100 if chance is None else _i(chance)
    avg_mins = minutes / gws_played
    start_rate = min(1.0, starts / gws_played)

    # Combine official fitness with squad nailedness
    if official_pct < 100:
        combined = int(round(official_pct * (0.65 + 0.35 * min(1.0, avg_mins / 65.0))))
        if official_pct >= 75:
            return max(40, combined), "شك بسيط (75%)", "doubt"
        return max(15, combined), f"شكوك قوية ({official_pct}%)", "risk"

    if minutes == 0:
        return 10, "احتياطي / لم يشارك", "low"

    if avg_mins >= 72 and start_rate >= 0.72:
        return 96, "أساسي مضمون", "nailed"
    if avg_mins >= 55 and start_rate >= 0.55:
        return 84, "مرجّح بقوة للبدء", "likely"
    if avg_mins >= 35:
        return 62, "عرضة للمداورة", "rotation"
    return 35, "بديل غالباً", "low"


def _compute_player_metrics(
    el: Dict[str, Any],
    team: Dict[str, Any],
    upcoming: List[Dict[str, Any]],
    target_gw: int,
    finished_gws: int,
) -> Dict[str, Any]:
    pos_id = _i(el.get("element_type"), 3)
    pos_info = POS_MAP.get(pos_id, POS_MAP[3])
    price = round(_i(el.get("now_cost")) / 10.0, 1)
    form = _f(el.get("form"))
    ep_next = _f(el.get("ep_next"))
    ppg = _f(el.get("points_per_game"))
    ict = _f(el.get("ict_index"))
    xgi = _f(el.get("expected_goal_involvements"))
    xg = _f(el.get("expected_goals"))
    xa = _f(el.get("expected_assists"))
    minutes = _i(el.get("minutes"))
    starts = _i(el.get("starts"))
    total_pts = _i(el.get("total_points"))
    ownership = _f(el.get("selected_by_percent"))
    transfers_in = _i(el.get("transfers_in_event"))
    transfers_out = _i(el.get("transfers_out_event"))
    net_transfers = transfers_in - transfers_out

    gw_fixtures = [f for f in upcoming if f["event"] == target_gw]
    is_blank = len(gw_fixtures) == 0
    is_double = len(gw_fixtures) >= 2

    if gw_fixtures:
        avg_fdr = sum(f["difficulty"] for f in gw_fixtures) / len(gw_fixtures)
        has_home = any(f["is_home"] for f in gw_fixtures)
    else:
        avg_fdr = 5.0
        has_home = False

    # Next 5 GWs FDR average
    fdr_5 = round(sum(f["difficulty"] for f in upcoming) / len(upcoming), 2) if upcoming else 3.5

    # Playing probability
    play_pct, play_tag, play_level = _estimate_playing_probability(el, finished_gws)

    # Smart Projected Score (0..20 scale, roughly expected GW points + reliability)
    # Bayesian shrinkage on xGI/90 avoids small-sample inflation for low-minute players
    xgi_per_90 = (xgi / (minutes + 270.0) * 90.0) if minutes > 0 else 0.0
    fdr_boost = (3.3 - avg_fdr) * 0.75
    home_boost = 0.35 if has_home else 0.0
    dgw_mult = 1.72 if is_double else (0.0 if is_blank else 1.0)
    pen_boost = 0.55 if el.get("penalties_order") == 1 else 0.0
    set_piece_boost = 0.25 if (el.get("corners_and_indirect_freekicks_order") == 1 or el.get("direct_freekicks_order") == 1) else 0.0

    base_quality = (
        ep_next * 0.45
        + form * 0.30
        + ppg * 0.15
        + min(3.5, xgi_per_90 * 3.2) * 0.25
        + fdr_boost
        + home_boost
        + pen_boost
        + set_piece_boost
    )

    availability_factor = play_pct / 100.0
    projected_score = round(max(0.0, base_quality * dgw_mult * availability_factor), 2)

    # Captaincy score favors high ceiling attackers/mids with penalties, form, easy home fixture, or DGW
    pos_cap_bonus = {1: 0.55, 2: 0.72, 3: 1.08, 4: 1.06}.get(pos_id, 1.0)
    min_reliability = 1.0 if (finished_gws < 3 or minutes >= 360) else max(0.55, minutes / 360.0)
    captain_score = round(
        max(
            0.0,
            (projected_score * 0.62 + form * 0.35 + min(4.0, xgi_per_90 * 4.5) * 0.45 + pen_boost * 1.4 + fdr_boost * 0.8 + home_boost)
            * pos_cap_bonus
            * min_reliability
            * (1.55 if is_double else (0.0 if is_blank else 1.0))
            * (1.0 if play_pct >= 80 else play_pct / 115.0),
        ),
        2,
    )

    # Free Hit score: 100% single-GW explosive ceiling (heavy weight on THIS GW fixture, home, DGW, ep_next)
    fh_fdr_boost = (3.4 - avg_fdr) * 1.15
    free_hit_score = round(
        max(
            0.0,
            (ep_next * 0.55 + form * 0.25 + min(3.8, xgi_per_90 * 3.8) * 0.35 + fh_fdr_boost + (0.45 if has_home else 0.0) + pen_boost)
            * (1.82 if is_double else (0.0 if is_blank else 1.0))
            * (1.0 if play_pct >= 85 else (play_pct / 105.0)),
        ),
        2,
    )

    # Wildcard score: next 5 GWs sustainability (easy 5-GW schedule, nailed minutes, ppg, form, value)
    fdr5_boost = (3.3 - fdr_5) * 1.35
    value_per_m = (ppg / max(4.0, price)) * 2.2
    status_code = el.get("status", "a")
    wc_fit_mult = 0.15 if status_code in ("i", "u", "n") else (0.65 if status_code == "s" else (0.8 if status_code == "d" else 1.0))
    wc_nailed = 1.05 if play_pct >= 90 else (0.95 if play_pct >= 80 else (0.65 if play_pct >= 60 else 0.3))
    wildcard_score = round(
        max(
            0.0,
            (ppg * 0.35 + form * 0.30 + ep_next * 0.20 + min(3.5, xgi_per_90 * 3.2) * 0.30 + fdr5_boost + value_per_m * 0.35 + pen_boost * 0.7)
            * wc_fit_mult
            * wc_nailed,
        ),
        2,
    )

    status_info = STATUS_MAP.get(status_code, STATUS_MAP["a"])
    raw_news = (el.get("news") or "").strip()

    # Player overall Rating out of 10 + Clear Buy/Avoid Verdict in Arabic
    # Smoothly calibrated so nailed regular starters score 5.5-7.5 and elite in-form stars score 7.6-9.8
    raw_10 = (
        1.6
        + min(2.7, projected_score * 0.42)
        + min(2.2, wildcard_score * 0.34)
        + min(1.5, form * 0.23)
        + min(1.1, ppg * 0.22)
        + min(0.8, max(0.0, (3.6 - fdr_5) * 0.55))
        + (0.45 if el.get("penalties_order") == 1 else 0.0)
        + (0.45 if play_pct >= 90 else (0.15 if play_pct >= 75 else (-2.2 if play_pct < 40 else -0.8)))
    )
    if status_code in ("i", "u", "n"):
        raw_10 = min(raw_10 * 0.35, 3.2)
    elif status_code == "s":
        raw_10 = min(raw_10 * 0.55, 4.5)
    elif status_code == "d":
        raw_10 = min(raw_10 * 0.85, 7.2)
    if minutes == 0 and finished_gws >= 3:
        raw_10 = min(raw_10, 2.2)
    rating_10 = round(max(1.0, min(9.9, raw_10)), 1)

    if status_code in ("i", "u", "n") or play_pct < 35:
        verdict = "avoid"
        verdict_ar = "لا تجيبه حالياً"
    elif status_code == "s":
        verdict = "avoid"
        verdict_ar = "موقوف — لا تجيبه"
    elif rating_10 >= 7.6 and play_pct >= 75 and not is_blank:
        verdict = "buy"
        verdict_ar = "جيبه بقوة"
    elif rating_10 >= 6.4 and play_pct >= 65:
        verdict = "consider"
        verdict_ar = "خيار جيد"
    elif rating_10 >= 5.2 and play_pct >= 50:
        verdict = "hold"
        verdict_ar = "احتفظ به / راقبه"
    else:
        verdict = "avoid"
        verdict_ar = "لا تجيبه حالياً"

    verdict_reasons: List[str] = []
    if status_code == "i":
        verdict_reasons.append(f"اللاعب مصاب حالياً ({_translate_news_ar(raw_news) or 'غير جاهز'})")
    elif status_code == "s":
        verdict_reasons.append(f"موقوف حالياً ({_translate_news_ar(raw_news) or 'بطاقات/إيقاف'})")
    elif status_code == "d":
        verdict_reasons.append(f"شكوك حول مشاركته ({el.get('chance_of_playing_next_round') or 50}%) — انتظر المؤتمر الصحفي")
    elif play_pct >= 90:
        verdict_reasons.append("أساسي مضمون ويلعب دقائق ثابتة مع فريقه")
    elif play_pct < 50:
        verdict_reasons.append("دقائق لعبه قليلة جداً أو عرضة مستمرة للدكة")

    if is_double:
        verdict_reasons.append("عنده جولة مزدوجة (مباراتان) — فرصة ممتازة للنقاط!")
    elif is_blank:
        verdict_reasons.append("لا يملك مباراة في هذه الجولة (Blank GW)")
    elif fdr_5 <= 2.65:
        verdict_reasons.append(f"جدول مبارياته القادم سهل جداً (متوسط صعوبة {fdr_5}/5)")
    elif fdr_5 >= 3.45:
        verdict_reasons.append(f"جدول مبارياته القادم صعب نسبياً (متوسط صعوبة {fdr_5}/5)")

    if form >= 5.5:
        verdict_reasons.append(f"يمر بفورمة رائعة حالياً ({form} نقطة/مباراة)")
    elif form <= 2.0 and minutes > 0:
        verdict_reasons.append(f"مستواه الرقمي منخفض مؤخراً (فورمة {form})")

    if el.get("penalties_order") == 1:
        verdict_reasons.append("المسدد الأول لركلات الجزاء مما يرفع سقف نقاطه")
    elif xgi_per_90 >= 0.45:
        verdict_reasons.append(f"خطورة هجومية واضحة في الأرقام (xGI/90 = {round(xgi_per_90, 2)})")
    elif ppg / max(4.0, price) >= 0.65 and minutes >= 270:
        verdict_reasons.append(f"قيمة ممتازة مقابل سعره (£{price}m)")

    if not verdict_reasons:
        verdict_reasons.append(f"معدل نقاطه {round(ppg, 1)}/مباراة وتوقعه للجولة {projected_score} نقطة")

    compact_upcoming = [
        {
            "event": f["event"],
            "opponent_short": f["opponent_short"],
            "opponent_ar": f["opponent_ar"],
            "is_home": f["is_home"],
            "difficulty": f["difficulty"],
        }
        for f in upcoming[:5]
    ]

    return {
        "id": el["id"],
        "code": el.get("code"),
        "web_name": el.get("web_name", ""),
        "full_name": f"{el.get('first_name', '')} {el.get('second_name', '')}".strip(),
        "team_id": team["id"],
        "team_name": team["name"],
        "team_short": team["short_name"],
        "team_ar": team["ar_name"],
        "team_badge": team["badge"],
        "team_code": team["code"],
        "photo": f"https://resources.premierleague.com/premierleague25/photos/players/110x140/{el.get('code')}.png",
        "pos_id": pos_id,
        "pos_code": pos_info["code"],
        "pos_ar": pos_info["ar"],
        "price": price,
        "total_points": total_pts,
        "form": round(form, 1),
        "ep_next": round(ep_next, 1),
        "ppg": round(ppg, 1),
        "minutes": minutes,
        "starts": starts,
        "goals": _i(el.get("goals_scored")),
        "assists": _i(el.get("assists")),
        "clean_sheets": _i(el.get("clean_sheets")),
        "bonus": _i(el.get("bonus")),
        "xg": round(xg, 2),
        "xa": round(xa, 2),
        "xgi": round(xgi, 2),
        "xgi_per_90": round(xgi_per_90, 2),
        "ict": round(ict, 1),
        "ownership": round(ownership, 1),
        "transfers_in": transfers_in,
        "transfers_out": transfers_out,
        "net_transfers": net_transfers,
        "penalties": el.get("penalties_order") == 1,
        "set_pieces": (
            el.get("corners_and_indirect_freekicks_order") == 1
            or el.get("direct_freekicks_order") == 1
        ),
        "status": status_code,
        "status_ar": status_info["ar"],
        "status_level": status_info["level"],
        "chance_of_playing": 100 if el.get("chance_of_playing_next_round") is None and status_code == "a" else _i(el.get("chance_of_playing_next_round"), 0),
        "play_probability": play_pct,
        "play_tag_ar": play_tag,
        "play_level": play_level,
        "news": raw_news,
        "news_ar": _translate_news_ar(raw_news),
        "news_added": el.get("news_added"),
        "gw_fixtures": [f for f in compact_upcoming if f["event"] == target_gw],
        "upcoming_fixtures": compact_upcoming,
        "is_blank": is_blank,
        "is_double": is_double,
        "gw_fdr": round(avg_fdr, 1),
        "fdr_5": fdr_5,
        "cs_prob": team.get("gw_cs_prob", 0),
        "projected_score": projected_score,
        "free_hit_score": free_hit_score,
        "wildcard_score": wildcard_score,
        "captain_score": captain_score,
        "rating_10": rating_10,
        "verdict": verdict,
        "verdict_ar": verdict_ar,
        "verdict_reasons": verdict_reasons[:4],
    }


def _build_captain_reasons(p: Dict[str, Any]) -> List[str]:
    reasons = []
    if p["is_double"]:
        reasons.append("مباراة مزدوجة (Double GW) تضاعف فرص النقاط!")
    elif p["gw_fixtures"]:
        fx = p["gw_fixtures"][0]
        loc = "على أرضه" if fx["is_home"] else "خارج أرضه"
        if fx["difficulty"] <= 2:
            reasons.append(f"مواجهة سهلة {loc} أمام {fx['opponent_ar']} (صعوبة {fx['difficulty']}/5)")
        else:
            reasons.append(f"مواجهة {loc} أمام {fx['opponent_ar']} (صعوبة {fx['difficulty']}/5)")
    if p["form"] >= 6.0:
        reasons.append(f"فورمة نارية حالياً بمعدل {p['form']} نقطة/مباراة")
    elif p["form"] >= 4.0:
        reasons.append(f"ثبات ممتاز في المستوى (فورمة {p['form']})")
    if p["penalties"]:
        reasons.append("المسدد الأول لركلات الجزاء في فريقه")
    if p["xgi_per_90"] >= 0.55:
        reasons.append(f"خطورة هجومية عالية جداً (xGI/90 = {p['xgi_per_90']})")
    if p["play_probability"] >= 90:
        reasons.append("مضمون اللعب أساسياً بنسبة عالية")
    if not reasons:
        reasons.append(f"توقعات نقاط مرتفعة ({p['ep_next']} نقطة متوقعة)")
    return reasons[:4]


def _build_squad_by_mode(players: List[Dict[str, Any]], mode: str = "experts") -> Dict[str, Any]:
    """
    Builds a £100.0m valid 15-man FPL squad (2 GK, 5 DEF, 5 MID, 3 FWD, max 3/club) for:
      - 'experts': balanced GW optimal XI
      - 'free_hit' / 'free_hit_safe': ultra-cheap bench, highest single-GW projected XI
      - 'free_hit_attack': heavy attacking 3-4-3 / 3-5-2 prioritizing high xGI MIDs & FWDs
      - 'free_hit_diff': explosive differential Free Hit (<20% ownership focus)
      - 'wildcard' / 'wildcard_balanced': balanced 15-man squad for next 5 GWs
      - 'wildcard_defense': Big-at-the-Back & Clean Sheet specialists (4-4-2 / 4-3-3 / 5-3-2)
      - 'wildcard_value': high value-per-million & differentials with £1.5m+ bank flexibility
    """
    score_fn = lambda x: x["projected_score"]
    allowed_formations = [(3, 4, 3), (3, 5, 2), (4, 4, 2), (4, 3, 3), (4, 5, 1), (5, 3, 2), (5, 4, 1)]
    budget_limit = 100.0
    bench_mode = "balanced"
    price_penalty = 0.11

    if mode in ("free_hit", "free_hit_safe"):
        score_fn = lambda x: x["free_hit_score"]
        pool = [p for p in players if p["play_probability"] >= 75 and not p["is_blank"]]
        bench_mode = "cheapest"
        price_penalty = 0.04
        title_ar = "فري هيت #1 — التشكيلة الآمنة (أعلى نقاط)"
        subtitle_ar = "مبنية لجولة واحدة فقط: أرخص دكة ممكنة لضخ كامل الميزانية في أضمن وأعلى 11 لاعب متوقعين للنقاط."
        short_tab = "1️⃣ الآمنة (أعلى نقاط)"
    elif mode == "free_hit_attack":
        score_fn = lambda x: x["free_hit_score"] * (1.22 if x["pos_id"] in (3, 4) else 0.78) + (x["xgi_per_90"] * 2.2 if x["pos_id"] in (3, 4) else 0.0)
        pool = [p for p in players if p["play_probability"] >= 75 and not p["is_blank"]]
        bench_mode = "cheapest"
        price_penalty = 0.02
        allowed_formations = [(3, 4, 3), (3, 5, 2)]
        title_ar = "فري هيت #2 — الهجومية النارية (3-4-3 / 3-5-2)"
        subtitle_ar = "دفاع اقتصادي لصب كامل الميزانية في أقوى خط وسط وثلاثي هجوم بأعلى خطورة تهديفية (xGI) للجولة."
        short_tab = "2️⃣ الهجومية النارية"
    elif mode == "free_hit_diff":
        score_fn = lambda x: x["free_hit_score"] * (1.30 if x["ownership"] < 12.0 else (1.12 if x["ownership"] < 22.0 else 0.72))
        pool = [p for p in players if p["play_probability"] >= 75 and not p["is_blank"] and p["ownership"] < 28.0]
        if len(pool) < 40:
            pool = [p for p in players if p["play_probability"] >= 75 and not p["is_blank"]]
        bench_mode = "cheapest"
        price_penalty = 0.05
        title_ar = "فري هيت #3 — الدفرنشال والمخاطرة الذكية"
        subtitle_ar = "تركز على نجوم بنسبة ملكية منخفضة وسقف نقاط عالٍ لقلب الطاولة وتقليص الفارق في دوريك المصغّر."
        short_tab = "3️⃣ دفرنشال ومخاطرة"
    elif mode in ("wildcard", "wildcard_balanced"):
        score_fn = lambda x: x["wildcard_score"]
        pool = [p for p in players if p["play_probability"] >= 78 and p["status"] == "a"]
        bench_mode = "playable"
        price_penalty = 0.14
        title_ar = "وايلد كارد #1 — المتوازنة (للـ 5 جولات القادمة)"
        subtitle_ar = "أفضل توازن طويل المدى: جدول مباريات سهل للـ 5 جولات القادمة + أساسيين مضمونين + دكة بدلاء قوية."
        short_tab = "1️⃣ المتوازنة (5 جولات)"
    elif mode == "wildcard_defense":
        score_fn = lambda x: x["wildcard_score"] * (1.28 if x["pos_id"] in (1, 2) else 0.92) + ((x.get("cs_prob", 0) / 22.0) if x["pos_id"] in (1, 2) else 0.0)
        pool = [p for p in players if p["play_probability"] >= 80 and p["status"] == "a"]
        bench_mode = "playable"
        price_penalty = 0.12
        allowed_formations = [(4, 4, 2), (4, 3, 3), (5, 3, 2), (5, 4, 1)]
        title_ar = "وايلد كارد #2 — الدفاع الحديدي والكلين شيت"
        subtitle_ar = "تشكيلة تعتمد على 4–5 مدافعين وأقوى الحراس من فرق الكلين شيت والجدول السهل مع أظهرة هجومية."
        short_tab = "2️⃣ الدفاع والكلين شيت"
    elif mode == "wildcard_value":
        score_fn = lambda x: x["wildcard_score"] * (1.20 if x["ownership"] < 18.0 else 0.95) + ((x["ppg"] / max(4.0, x["price"])) * 2.4)
        pool = [p for p in players if p["play_probability"] >= 78 and p["status"] == "a"]
        bench_mode = "playable"
        budget_limit = 98.2  # Keeps ~£1.8m+ in bank for flexible transfers!
        price_penalty = 0.22
        title_ar = "وايلد كارد #3 — القيمة والدفرنشال + سيولة بالبنك"
        subtitle_ar = "أعلى قيمة مقابل السعر مع مواهب منخفضة الملكية، وتترك لك ~£2m في البنك لمرونة التبديلات القادمة."
        short_tab = "3️⃣ القيمة والسيولة"
    else:
        score_fn = lambda x: x["projected_score"]
        pool = [p for p in players if p["play_probability"] >= 70 and not p["is_blank"]]
        bench_mode = "balanced"
        price_penalty = 0.11
        title_ar = "تشكيلة الخبراء المثالية"
        subtitle_ar = "متوازنة ضمن ميزانية £100m وبحد أقصى 3 لاعبين من نفس النادي بناءً على التوقعات، الفورمة، xGI وصعوبة المباريات."
        short_tab = "الخبراء"

    if len(pool) < 40:
        pool = [p for p in players if p["status"] in ("a", "d")]

    by_pos: Dict[int, List[Dict[str, Any]]] = {1: [], 2: [], 3: [], 4: []}
    for p in pool:
        by_pos[p["pos_id"]].append(p)

    for pos in by_pos:
        by_pos[pos].sort(key=lambda x: (score_fn(x), x["total_points"]), reverse=True)

    squad: List[Dict[str, Any]] = []
    used_ids = set()
    team_counts: Dict[int, int] = {}

    def can_add(pl: Dict[str, Any], max_cost: float) -> bool:
        if pl["id"] in used_ids:
            return False
        if team_counts.get(pl["team_id"], 0) >= 3:
            return False
        if pl["price"] > max_cost + 1e-6:
            return False
        return True

    # 1) Pick 4 bench slots according to strategy
    if bench_mode == "cheapest":
        for pos in (1, 2, 3, 4):
            cands = sorted(
                [p for p in players if p["pos_id"] == pos],
                key=lambda x: (x["price"], -x["play_probability"], -score_fn(x)),
            )
            for c in cands:
                if can_add(c, budget_limit):
                    squad.append(c)
                    used_ids.add(c["id"])
                    team_counts[c["team_id"]] = team_counts.get(c["team_id"], 0) + 1
                    break
    elif bench_mode == "playable":
        wc_bench = [(1, 4.7), (2, 4.7), (3, 5.6), (4, 6.0)]
        for pos, max_p in wc_bench:
            cands = [p for p in by_pos[pos] if p["price"] <= max_p and p["play_probability"] >= 80]
            if not cands:
                cands = sorted(by_pos[pos], key=lambda x: x["price"])
            for c in cands:
                if can_add(c, budget_limit):
                    squad.append(c)
                    used_ids.add(c["id"])
                    team_counts[c["team_id"]] = team_counts.get(c["team_id"], 0) + 1
                    break
    else:
        bench_targets = [(1, 4.6), (2, 4.6), (3, 5.2), (4, 5.5)]
        for pos, max_p in bench_targets:
            cands = [p for p in by_pos[pos] if p["price"] <= max_p]
            if not cands:
                cands = sorted(by_pos[pos], key=lambda x: x["price"])
            for c in cands:
                if can_add(c, budget_limit):
                    squad.append(c)
                    used_ids.add(c["id"])
                    team_counts[c["team_id"]] = team_counts.get(c["team_id"], 0) + 1
                    break

    # 2) Fill remaining 11 starter slots: 1 GK, 4 DEF, 4 MID, 2 FWD
    starter_slots = [1, 4, 4, 3, 3, 3, 3, 2, 2, 2, 2]
    min_pos_cost = {
        pos: (min(p["price"] for p in by_pos[pos]) if by_pos[pos] else 4.5)
        for pos in (1, 2, 3, 4)
    }

    current_cost = sum(p["price"] for p in squad)

    for idx, pos in enumerate(starter_slots):
        remaining_after = starter_slots[idx + 1 :]
        reserve = sum(min_pos_cost[rpos] for rpos in remaining_after)
        max_affordable = budget_limit - current_cost - reserve

        cands = [p for p in by_pos[pos] if can_add(p, max_affordable)]
        if not cands:
            cands = sorted(
                [p for p in players if p["pos_id"] == pos and p["id"] not in used_ids and team_counts.get(p["team_id"], 0) < 3],
                key=lambda x: x["price"],
            )
        if not cands:
            continue

        cands.sort(
            key=lambda x: score_fn(x) - max(0.0, (x["price"] - 7.5) * price_penalty),
            reverse=True,
        )
        chosen = cands[0]
        squad.append(chosen)
        used_ids.add(chosen["id"])
        team_counts[chosen["team_id"]] = team_counts.get(chosen["team_id"], 0) + 1
        current_cost = round(current_cost + chosen["price"], 1)

    # 3) Local upgrade pass (for Free Hit, only upgrade the 11 starters i >= 4 so bench stays ultra-cheap!)
    upgrade_indices = list(range(4, len(squad))) if bench_mode == "cheapest" else list(range(len(squad)))
    for _ in range(45):
        improved = False
        remaining_budget = round(budget_limit - sum(p["price"] for p in squad), 1)
        squad_sorted = sorted(upgrade_indices, key=lambda i: score_fn(squad[i]))
        for i in squad_sorted:
            cur = squad[i]
            pos = cur["pos_id"]
            best_upgrade = None
            for cand in by_pos[pos][:80]:
                if cand["id"] in used_ids:
                    continue
                if score_fn(cand) <= score_fn(cur) + 0.05:
                    continue
                price_diff = round(cand["price"] - cur["price"], 1)
                if price_diff > remaining_budget + 1e-6:
                    continue
                new_club_count = team_counts.get(cand["team_id"], 0) + (0 if cand["team_id"] == cur["team_id"] else 1)
                if new_club_count > 3:
                    continue
                best_upgrade = cand
                break
            if best_upgrade:
                used_ids.remove(cur["id"])
                team_counts[cur["team_id"]] -= 1
                squad[i] = best_upgrade
                used_ids.add(best_upgrade["id"])
                team_counts[best_upgrade["team_id"]] = team_counts.get(best_upgrade["team_id"], 0) + 1
                improved = True
                break
        if not improved:
            break

    # Extra pass for Free Hit if budget still remains
    if bench_mode == "cheapest":
        for _ in range(15):
            remaining_budget = round(budget_limit - sum(p["price"] for p in squad), 1)
            if remaining_budget < 0.5:
                break
            improved = False
            for i in sorted(range(4, len(squad)), key=lambda idx: score_fn(squad[idx])):
                cur = squad[i]
                pos = cur["pos_id"]
                cands = sorted(by_pos[pos][:80], key=lambda x: (score_fn(x), x["projected_score"]), reverse=True)
                for cand in cands:
                    if cand["id"] in used_ids:
                        continue
                    if score_fn(cand) <= score_fn(cur) + 0.08:
                        continue
                    if round(cand["price"] - cur["price"], 1) > remaining_budget + 1e-6:
                        continue
                    new_club_count = team_counts.get(cand["team_id"], 0) + (0 if cand["team_id"] == cur["team_id"] else 1)
                    if new_club_count > 3:
                        continue
                    used_ids.remove(cur["id"])
                    team_counts[cur["team_id"]] -= 1
                    squad[i] = cand
                    used_ids.add(cand["id"])
                    team_counts[cand["team_id"]] = team_counts.get(cand["team_id"], 0) + 1
                    improved = True
                    break
                if improved:
                    break
            if not improved:
                break

    # 4) Pick optimal valid starting XI from the 15-man squad
    gks = sorted([p for p in squad if p["pos_id"] == 1], key=score_fn, reverse=True)
    defs = sorted([p for p in squad if p["pos_id"] == 2], key=score_fn, reverse=True)
    mids = sorted([p for p in squad if p["pos_id"] == 3], key=score_fn, reverse=True)
    fwds = sorted([p for p in squad if p["pos_id"] == 4], key=score_fn, reverse=True)

    best_xi: List[Dict[str, Any]] = []
    best_formation = "3-4-3"
    best_total = -1.0

    for d, m, f in allowed_formations:
        if len(gks) >= 1 and len(defs) >= d and len(mids) >= m and len(fwds) >= f:
            xi = [gks[0]] + defs[:d] + mids[:m] + fwds[:f]
            score = sum(score_fn(p) for p in xi)
            if score > best_total:
                best_total = score
                best_xi = xi
                best_formation = f"{d}-{m}-{f}"

    xi_ids = {p["id"] for p in best_xi}
    bench_gk = [p for p in gks if p["id"] not in xi_ids]
    bench_out = sorted([p for p in squad if p["id"] not in xi_ids and p["pos_id"] != 1], key=score_fn, reverse=True)
    bench = bench_gk + bench_out

    xi_by_cap = sorted(best_xi, key=lambda x: x["captain_score"], reverse=True)
    captain_id = xi_by_cap[0]["id"] if xi_by_cap else None
    vice_id = xi_by_cap[1]["id"] if len(xi_by_cap) > 1 else None

    total_cost = round(sum(p["price"] for p in squad), 1)
    xi_cost = round(sum(p["price"] for p in best_xi), 1)
    xi_projected = round(sum(p["projected_score"] for p in best_xi) + (xi_by_cap[0]["projected_score"] if xi_by_cap else 0.0), 1)
    avg_fdr_5 = round(sum(p["fdr_5"] for p in best_xi) / max(1, len(best_xi)), 2)

    return {
        "mode": mode,
        "short_tab": short_tab,
        "title_ar": title_ar,
        "subtitle_ar": subtitle_ar,
        "formation": best_formation,
        "total_cost": total_cost,
        "xi_cost": xi_cost,
        "bank": round(max(0.0, 100.0 - total_cost), 1),
        "projected_points": xi_projected,
        "avg_fdr_5": avg_fdr_5,
        "captain_id": captain_id,
        "vice_captain_id": vice_id,
        "starting_xi": {
            "GKP": [p for p in best_xi if p["pos_id"] == 1],
            "DEF": [p for p in best_xi if p["pos_id"] == 2],
            "MID": [p for p in best_xi if p["pos_id"] == 3],
            "FWD": [p for p in best_xi if p["pos_id"] == 4],
        },
        "bench": bench,
    }


def _compact_squad_ids(sq: Dict[str, Any]) -> Dict[str, Any]:
    """Converts full player dicts inside a squad to integer IDs to keep API payload super fast."""
    return {
        **sq,
        "starting_xi": {
            pos: [p["id"] for p in plist]
            for pos, plist in sq["starting_xi"].items()
        },
        "bench": [p["id"] for p in sq["bench"]],
    }


def _generate_smart_tips(
    players: List[Dict[str, Any]],
    captains: List[Dict[str, Any]],
    differentials: List[Dict[str, Any]],
    injuries: List[Dict[str, Any]],
    fixture_ticker: List[Dict[str, Any]],
    gw_info: Dict[str, Any],
) -> List[Dict[str, str]]:
    tips = []
    if captains:
        c = captains[0]
        tips.append({
            "category": "الكبتنة",
            "icon": "crown",
            "title": f"الخيار الأول للكابتن: {c['web_name']} ({c['team_ar']})",
            "body": f"يتصدر {c['web_name']} تقييم الكبتنة للجولة {gw_info['id']} بمتوقع {c['projected_score']} نقطة وفورمة {c['form']}. " + (c["captain_reasons"][0] if c.get("captain_reasons") else ""),
        })

    if fixture_ticker:
        easiest = fixture_ticker[:3]
        names = "، ".join(t["ar_name"] for t in easiest)
        tips.append({
            "category": "جدول المباريات",
            "icon": "calendar",
            "title": f"أسهل جدول في الـ 5 جولات القادمة: {names}",
            "body": f"الاستثمار في لاعبي {easiest[0]['ar_name']} و{easiest[1]['ar_name']} يعطيك أفضلية واضحة في الجولات المقبلة بمتوسط صعوبة ({easiest[0]['avg_fdr_5']}/5).",
        })

    if differentials:
        d = differentials[0]
        tips.append({
            "category": "دفرنشال الجولة",
            "icon": "sparkles",
            "title": f"خيار مفاجئ بنسبة ملكية {d['ownership']}%: {d['web_name']}",
            "body": f"سعره £{d['price']}m فقط مع توقع {d['projected_score']} نقطة في الجولة القادمة، مثالي لتقليص الفارق في دوريك المصغّر.",
        })

    high_owned_injured = [p for p in injuries if p["ownership"] >= 8.0][:3]
    if high_owned_injured:
        names = "، ".join(f"{p['web_name']} ({p['chance_of_playing']}%)" for p in high_owned_injured)
        tips.append({
            "category": "تنبيه إصابات مهم",
            "icon": "alert",
            "title": f"راقب المؤتمرات الصحفية قبل الديدلاين",
            "body": f"أسماء عالية الملكية عليها علامات استفهام حالياً: {names}. لا تتسرع بالتبديل قبل المؤتمرات الصحفية يوم الجمعة.",
        })

    dgw_teams = [t["ar_name"] for t in fixture_ticker if any(len([x for x in t["fixtures"] if x["event"] == gw_info["id"]]) >= 2 for _ in [0])]
    if dgw_teams:
        tips.append({
            "category": "جولة مزدوجة (DGW)",
            "icon": "zap",
            "title": f"فرق تلعب مباراتين في الجولة {gw_info['id']}",
            "body": f"فرق {', '.join(dgw_teams)} عندها دبل قيم ويك! فكّر في تفعيل التربل كابتن أو التركيز على لاعبيهم.",
        })
    else:
        tips.append({
            "category": "نصيحة ذهبية",
            "icon": "shield",
            "title": "تجنّب السالب (-4) إلا للضرورة القصوى",
            "body": "اللاعب البديل يحتاج يجيب أكثر من 4 نقاط فوق لاعبك الحالي فقط لتعويض الخصم. احتفظ بتبديلاتك المجانية (تتراكم حتى 5 تبديلات).",
        })

    return tips


def get_fpl_dashboard(force_refresh: bool = False) -> Dict[str, Any]:
    bootstrap = _fetch_json("bootstrap-static/", force_refresh=force_refresh)
    fixtures = _fetch_json("fixtures/", force_refresh=force_refresh)

    events = bootstrap.get("events", [])
    teams_raw = bootstrap.get("teams", [])
    elements_raw = bootstrap.get("elements", [])

    # Determine target (upcoming) GW and current GW
    next_event = next((e for e in events if e.get("is_next")), None)
    curr_event = next((e for e in events if e.get("is_current")), None)
    if next_event:
        target_event = next_event
    elif curr_event:
        target_event = curr_event
    elif events:
        target_event = events[-1]
    else:
        target_event = {"id": 1, "name": "Gameweek 1", "deadline_time": None}

    target_gw = _i(target_event.get("id"), 1)
    finished_gws = sum(1 for e in events if e.get("finished"))

    teams_by_id: Dict[int, Dict[str, Any]] = {}
    for t in teams_raw:
        name = t.get("name", "")
        teams_by_id[t["id"]] = {
            "id": t["id"],
            "code": t.get("code"),
            "name": name,
            "short_name": t.get("short_name", ""),
            "ar_name": TEAM_ARABIC_NAMES.get(name, name),
            "badge": f"https://resources.premierleague.com/premierleague/badges/70/t{t.get('code')}.png",
            "strength": _i(t.get("strength"), 3),
            "str_att_h": _i(t.get("strength_attack_home"), 1150),
            "str_att_a": _i(t.get("strength_attack_away"), 1150),
            "str_def_h": _i(t.get("strength_defence_home"), 1150),
            "str_def_a": _i(t.get("strength_defence_away"), 1150),
        }

    team_fixtures = _build_team_fixtures_map(fixtures, teams_by_id, target_gw)

    # Compute real team defensive solidity from players' season expected_goals_conceded & clean_sheets
    team_xgc_per_90: Dict[int, float] = {}
    for tid in teams_by_id:
        t_els = [e for e in elements_raw if e.get("team") == tid and _i(e.get("minutes")) >= 270]
        if t_els:
            best_def = max(t_els, key=lambda x: _i(x.get("minutes")))
            mins = max(90, _i(best_def.get("minutes")))
            xgc90 = _f(best_def.get("expected_goals_conceded")) / mins * 90.0
            team_xgc_per_90[tid] = max(0.65, min(2.2, xgc90))
        else:
            team_xgc_per_90[tid] = 1.32

    # Calculate realistic Clean Sheet Probability % for every team in target_gw (Poisson model)
    clean_sheet_teams: List[Dict[str, Any]] = []
    for tid, t in teams_by_id.items():
        gw_fxs = [f for f in team_fixtures.get(tid, []) if f["event"] == target_gw]
        if not gw_fxs:
            t["gw_cs_prob"] = 0
            continue
        no_cs_prob = 1.0
        base_def_xgc = team_xgc_per_90.get(tid, 1.32)
        for fx in gw_fxs:
            opp = teams_by_id.get(fx["opponent_id"], t)
            if fx["is_home"]:
                def_s = max(900, t["str_def_h"])
                opp_att = max(900, opp["str_att_a"])
                loc_mult = 0.85
            else:
                def_s = max(900, t["str_def_a"])
                opp_att = max(900, opp["str_att_h"])
                loc_mult = 1.14
            str_ratio = (opp_att / def_s) ** 1.8
            lam = (base_def_xgc * 0.55 + 1.28 * 0.45) * str_ratio * loc_mult + 0.16 * (fx["difficulty"] - 3)
            lam = max(0.58, min(2.40, lam))
            p_cs = math.exp(-lam)
            no_cs_prob *= (1.0 - p_cs)
        cs_pct = int(round((1.0 - no_cs_prob) * 100))
        t["gw_cs_prob"] = cs_pct
        first_fx = gw_fxs[0]
        opp_team = teams_by_id.get(first_fx["opponent_id"], {})
        clean_sheet_teams.append({
            "team_id": tid,
            "ar_name": t["ar_name"],
            "short_name": t["short_name"],
            "badge": t["badge"],
            "cs_prob": cs_pct,
            "is_home": first_fx["is_home"],
            "is_double": len(gw_fxs) >= 2,
            "opponent_ar": first_fx["opponent_ar"],
            "opponent_short": first_fx["opponent_short"],
            "opponent_badge": opp_team.get("badge", ""),
            "difficulty": first_fx["difficulty"],
        })
    clean_sheet_teams.sort(key=lambda x: x["cs_prob"], reverse=True)

    players = [
        _compute_player_metrics(
            el,
            teams_by_id[el["team"]],
            team_fixtures.get(el["team"], []),
            target_gw,
            finished_gws,
        )
        for el in elements_raw
        if el.get("team") in teams_by_id
    ]

    # 1. Best Captains (Top 8 overall + Top 3 Differential Captains < 12% owned)
    fit_players = [p for p in players if p["play_probability"] >= 65 and not p["is_blank"]]
    captains_sorted = sorted(fit_players, key=lambda x: x["captain_score"], reverse=True)[:8]
    for c in captains_sorted:
        c["captain_reasons"] = _build_captain_reasons(c)

    diff_captains = sorted(
        [p for p in fit_players if p["ownership"] < 12.0],
        key=lambda x: x["captain_score"],
        reverse=True,
    )[:4]
    for c in diff_captains:
        c["captain_reasons"] = _build_captain_reasons(c)

    # 2. Experts + 3 Free Hit Variants + 3 Wildcard Variants
    experts_squad = _build_squad_by_mode(players, mode="experts")
    fh_variants = [
        _compact_squad_ids(_build_squad_by_mode(players, mode="free_hit_safe")),
        _compact_squad_ids(_build_squad_by_mode(players, mode="free_hit_attack")),
        _compact_squad_ids(_build_squad_by_mode(players, mode="free_hit_diff")),
    ]
    wc_variants = [
        _compact_squad_ids(_build_squad_by_mode(players, mode="wildcard_balanced")),
        _compact_squad_ids(_build_squad_by_mode(players, mode="wildcard_defense")),
        _compact_squad_ids(_build_squad_by_mode(players, mode="wildcard_value")),
    ]

    # 3. Injuries, Suspensions & Doubtfuls (sorted by ownership desc so relevant FPL stars show first)
    injuries = sorted(
        [p for p in players if p["status"] != "a" or p["news"] != ""],
        key=lambda x: (x["ownership"], x["total_points"]),
        reverse=True,
    )

    # 4. Likely Starters & Rotation Watch (top relevant players grouped by playing probability)
    nailed_stars = sorted(
        [p for p in players if p["play_probability"] >= 85 and not p["is_blank"]],
        key=lambda x: (x["projected_score"], x["ownership"]),
        reverse=True,
    )[:24]

    rotation_risks = sorted(
        [p for p in players if 30 <= p["play_probability"] < 85 and (p["ownership"] >= 2.0 or p["price"] >= 6.0)],
        key=lambda x: (x["ownership"], x["price"]),
        reverse=True,
    )[:24]

    # 5. Differentials (<10% owned, high projected score)
    differentials = sorted(
        [p for p in fit_players if p["ownership"] < 10.0],
        key=lambda x: (x["projected_score"], x["form"]),
        reverse=True,
    )[:12]

    # 6. Hot Transfers In / Out
    hot_in = sorted(players, key=lambda x: x["transfers_in"], reverse=True)[:10]
    hot_out = sorted(players, key=lambda x: x["transfers_out"], reverse=True)[:10]

    # 7. Fixture Difficulty Ticker (all 20 teams, next 5 GWs)
    fixture_ticker = []
    for tid, t in teams_by_id.items():
        fxs = team_fixtures.get(tid, [])
        avg_fdr = round(sum(f["difficulty"] for f in fxs) / len(fxs), 2) if fxs else 3.5
        fixture_ticker.append({
            **t,
            "avg_fdr_5": avg_fdr,
            "fixtures": fxs[:6],
        })
    fixture_ticker.sort(key=lambda x: x["avg_fdr_5"])

    # 8. GW Fixtures List (matches for target_gw)
    gw_matches = []
    for fx in fixtures:
        if fx.get("event") == target_gw:
            th = teams_by_id.get(fx["team_h"])
            ta = teams_by_id.get(fx["team_a"])
            if th and ta:
                gw_matches.append({
                    "id": fx.get("id"),
                    "kickoff_time": fx.get("kickoff_time"),
                    "finished": bool(fx.get("finished")),
                    "started": bool(fx.get("started")),
                    "home": th,
                    "away": ta,
                    "home_score": fx.get("team_h_score"),
                    "away_score": fx.get("team_a_score"),
                    "home_fdr": fx.get("team_h_difficulty", 3),
                    "away_fdr": fx.get("team_a_difficulty", 3),
                })
    gw_matches.sort(key=lambda x: x.get("kickoff_time") or "")

    # Gameweek Meta
    gw_info = {
        "id": target_gw,
        "name": target_event.get("name", f"Gameweek {target_gw}"),
        "deadline_time": target_event.get("deadline_time"),
        "is_current": bool(target_event.get("is_current")),
        "is_next": bool(target_event.get("is_next")),
        "finished_gws": finished_gws,
        "current_gw_id": _i(curr_event.get("id"), target_gw) if curr_event else target_gw,
        "current_avg_score": _i(curr_event.get("average_entry_score")) if curr_event else 0,
        "current_highest_score": _i(curr_event.get("highest_score")) if curr_event else 0,
        "total_players_fpl": bootstrap.get("total_players", 0),
    }

    tips = _generate_smart_tips(players, captains_sorted, differentials, injuries, fixture_ticker, gw_info)

    # 8.5 Clean Sheet Players (nailed GKP & DEF with highest CS probability + attacking/form upside)
    clean_sheet_players = sorted(
        [
            p for p in players
            if p["pos_id"] in (1, 2)
            and p["play_probability"] >= 75
            and not p["is_blank"]
            and p.get("cs_prob", 0) >= 22
        ],
        key=lambda x: (x["cs_prob"] * 0.72 + x["projected_score"] * 2.4 + x["xgi_per_90"] * 10.0),
        reverse=True,
    )[:30]

    # All Premier League players sorted by overall rating_10 for the Players Explorer
    all_players = sorted(players, key=lambda x: (x["rating_10"], x["projected_score"], x["total_points"]), reverse=True)

    return {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "ai_configured": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
        "gameweek": gw_info,
        "teams": sorted(teams_by_id.values(), key=lambda x: x["ar_name"]),
        "gw_matches": gw_matches,
        "captains": captains_sorted,
        "differential_captains": diff_captains,
        "clean_sheet_teams": clean_sheet_teams,
        "clean_sheet_players": clean_sheet_players,
        "experts_squad": experts_squad,
        "squads": {
            "experts": _compact_squad_ids(experts_squad),
            "free_hit": fh_variants[0],
            "wildcard": wc_variants[0],
            "free_hit_list": fh_variants,
            "wildcard_list": wc_variants,
        },
        "injuries": injuries[:90],
        "injuries_summary": {
            "total_flagged": len(injuries),
            "injured": sum(1 for p in injuries if p["status"] == "i"),
            "doubtful": sum(1 for p in injuries if p["status"] == "d"),
            "suspended": sum(1 for p in injuries if p["status"] == "s"),
        },
        "nailed_starters": nailed_stars,
        "rotation_risks": rotation_risks,
        "differentials": differentials,
        "hot_transfers_in": hot_in,
        "hot_transfers_out": hot_out,
        "fixture_ticker": fixture_ticker,
        "tips": tips,
        "all_players": all_players,
    }
