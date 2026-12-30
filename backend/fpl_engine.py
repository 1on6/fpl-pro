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
    "Coventry": "كوفنتري",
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

    status_code = el.get("status", "a")
    status_info = STATUS_MAP.get(status_code, STATUS_MAP["a"])
    raw_news = (el.get("news") or "").strip()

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
        "photo": f"https://resources.premierleague.com/premierleague/photos/players/110x140/p{el.get('code')}.png",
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
        "gw_fixtures": gw_fixtures,
        "upcoming_fixtures": upcoming[:5],
        "is_blank": is_blank,
        "is_double": is_double,
        "gw_fdr": round(avg_fdr, 1),
        "fdr_5": fdr_5,
        "projected_score": projected_score,
        "captain_score": captain_score,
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


def _build_experts_squad(players: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Builds a realistic, high-scoring Experts / Scout XI within £100.0m budget (15 players: 2 GK, 5 DEF, 5 MID, 3 FWD),
    max 3 players per club, then picks the optimal valid starting XI + 4 bench + Captain & Vice-Captain.
    """
    # Filter to fit/likely players with non-blank fixtures (fallback to all available if preseason)
    pool = [p for p in players if p["play_probability"] >= 70 and not p["is_blank"]]
    if len(pool) < 40:
        pool = [p for p in players if p["status"] in ("a", "d")]

    quotas = {1: 2, 2: 5, 3: 5, 4: 3}
    # Start with cheapest active squad to guarantee budget feasibility
    by_pos: Dict[int, List[Dict[str, Any]]] = {1: [], 2: [], 3: [], 4: []}
    for p in pool:
        by_pos[p["pos_id"]].append(p)

    # Sort each position by projected score desc
    for pos in by_pos:
        by_pos[pos].sort(key=lambda x: (x["projected_score"], x["total_points"]), reverse=True)

    # Build starting-focused budget plan:
    # Pick 4 reliable budget bench players + 11 elite starters within £100m
    budget_limit = 100.0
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

    # 1) Pick 1 budget backup GK + 1 budget DEF + 1 budget MID + 1 budget FWD (total ~£18-19m)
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

    # Remaining slots to fill: 1 GK, 4 DEF, 4 MID, 2 FWD = 11 starters!
    starter_slots = [1, 4, 4, 3, 3, 3, 3, 2, 2, 2, 2]
    # Estimate minimum cost per remaining slot to avoid busting budget
    min_pos_cost = {
        pos: (min(p["price"] for p in by_pos[pos]) if by_pos[pos] else 4.5)
        for pos in (1, 2, 3, 4)
    }

    current_cost = sum(p["price"] for p in squad)

    # First pass: pick top value/score players while keeping reserve for remaining slots
    for idx, pos in enumerate(starter_slots):
        remaining_after = starter_slots[idx + 1 :]
        reserve = sum(min_pos_cost[rpos] for rpos in remaining_after)
        max_affordable = budget_limit - current_cost - reserve

        # Prefer high projected_score (weighted slightly by value so we don't blow all £80m on 3 players)
        cands = [p for p in by_pos[pos] if can_add(p, max_affordable)]
        if not cands:
            # Relax affordability strictly to cheapest legal player
            cands = sorted(
                [p for p in players if p["pos_id"] == pos and p["id"] not in used_ids and team_counts.get(p["team_id"], 0) < 3],
                key=lambda x: x["price"],
            )
        if not cands:
            continue

        # Score blend: early picks take highest projected, balanced with price
        cands.sort(
            key=lambda x: x["projected_score"] - max(0.0, (x["price"] - 7.5) * 0.12),
            reverse=True,
        )
        chosen = cands[0]
        squad.append(chosen)
        used_ids.add(chosen["id"])
        team_counts[chosen["team_id"]] = team_counts.get(chosen["team_id"], 0) + 1
        current_cost = round(current_cost + chosen["price"], 1)

    # Local upgrade pass: spend remaining budget upgrading any starter to a higher projected_score player
    for _ in range(30):
        improved = False
        remaining_budget = round(budget_limit - sum(p["price"] for p in squad), 1)
        squad_sorted = sorted(range(len(squad)), key=lambda i: squad[i]["projected_score"])
        for i in squad_sorted:
            cur = squad[i]
            pos = cur["pos_id"]
            best_upgrade = None
            for cand in by_pos[pos][:35]:
                if cand["id"] in used_ids:
                    continue
                if cand["projected_score"] <= cur["projected_score"] + 0.15:
                    continue
                price_diff = round(cand["price"] - cur["price"], 1)
                if price_diff > remaining_budget + 1e-6:
                    continue
                # Check club limit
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

    # Pick optimal valid starting XI from the 15-man squad
    gks = sorted([p for p in squad if p["pos_id"] == 1], key=lambda x: x["projected_score"], reverse=True)
    defs = sorted([p for p in squad if p["pos_id"] == 2], key=lambda x: x["projected_score"], reverse=True)
    mids = sorted([p for p in squad if p["pos_id"] == 3], key=lambda x: x["projected_score"], reverse=True)
    fwds = sorted([p for p in squad if p["pos_id"] == 4], key=lambda x: x["projected_score"], reverse=True)

    best_xi: List[Dict[str, Any]] = []
    best_formation = "3-4-3"
    best_total = -1.0

    formations = [(3, 4, 3), (3, 5, 2), (4, 4, 2), (4, 3, 3), (4, 5, 1), (5, 3, 2), (5, 4, 1)]
    for d, m, f in formations:
        if len(gks) >= 1 and len(defs) >= d and len(mids) >= m and len(fwds) >= f:
            xi = [gks[0]] + defs[:d] + mids[:m] + fwds[:f]
            score = sum(p["projected_score"] for p in xi)
            if score > best_total:
                best_total = score
                best_xi = xi
                best_formation = f"{d}-{m}-{f}"

    xi_ids = {p["id"] for p in best_xi}
    bench_gk = [p for p in gks if p["id"] not in xi_ids]
    bench_out = sorted([p for p in squad if p["id"] not in xi_ids and p["pos_id"] != 1], key=lambda x: x["projected_score"], reverse=True)
    bench = bench_gk + bench_out

    # Captain & Vice-Captain from XI
    xi_by_cap = sorted(best_xi, key=lambda x: x["captain_score"], reverse=True)
    captain_id = xi_by_cap[0]["id"] if xi_by_cap else None
    vice_id = xi_by_cap[1]["id"] if len(xi_by_cap) > 1 else None

    total_cost = round(sum(p["price"] for p in squad), 1)
    xi_projected = round(sum(p["projected_score"] for p in best_xi) + (xi_by_cap[0]["projected_score"] if xi_by_cap else 0.0), 1)

    return {
        "formation": best_formation,
        "total_cost": total_cost,
        "bank": round(max(0.0, 100.0 - total_cost), 1),
        "projected_points": xi_projected,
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
        }

    team_fixtures = _build_team_fixtures_map(fixtures, teams_by_id, target_gw)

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

    # 2. Experts / Optimal XI
    experts_squad = _build_experts_squad(players)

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

    # Top 80 players lightweight lookup for search / comparison
    top_players = sorted(players, key=lambda x: (x["projected_score"], x["total_points"]), reverse=True)[:100]

    return {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "ai_configured": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
        "gameweek": gw_info,
        "teams": sorted(teams_by_id.values(), key=lambda x: x["ar_name"]),
        "gw_matches": gw_matches,
        "captains": captains_sorted,
        "differential_captains": diff_captains,
        "experts_squad": experts_squad,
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
        "top_players": top_players,
    }
