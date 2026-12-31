/* FPL Pro Arabia — Frontend Application */

const state = {
  fpl: null,
  news: null,
  experts: null,
  newsTranslated: {},    // index (1-based) -> {title_ar, summary_ar, fpl_impact}
  expertsTranslated: {}, // index (1-based) -> {title_ar, summary_ar, takeaway}
  activeTab: "home",
  activeSquadMode: "experts", // experts | free_hit | wildcard
  activeSquadVariant: 0,      // 0, 1, 2 for free_hit & wildcard
  activeCsPos: "all",
  activeExpertsTopic: "all",
  activeNewsTag: "all",
  playersLimit: 36,
  chatHistory: [],
  countdownTimer: null,
  autoRefreshTimer: null,
  deferredInstallPrompt: null,
  playerMap: new Map(),
};

const STORAGE_KEY_GEMINI = "fpl_pro_gemini_key";
const FALLBACK_AVATAR = "data:image/svg+xml;utf8," + encodeURIComponent(
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 80"><rect width="80" height="80" fill="#142038"/><circle cx="40" cy="30" r="15" fill="#334155"/><path d="M16 74c3-16 14-24 24-24s21 8 24 24" fill="#334155"/></svg>`
);

function getTeamCode(teamId) {
  const t = (state.fpl?.teams || []).find((x) => x.id === teamId);
  return t ? t.code : null;
}

window.handlePlayerImgErr = function (img) {
  const step = Number(img.dataset.step || 0);
  const code = img.dataset.code || "";
  const tcode = img.dataset.tcode || "";
  const isGk = img.dataset.gk === "1";

  if (step === 0 && code) {
    img.dataset.step = "1";
    img.src = `https://resources.premierleague.com/premierleague/photos/players/110x140/p${code}.png`;
  } else if (step <= 1 && tcode) {
    img.dataset.step = "2";
    img.style.objectFit = "contain";
    img.style.padding = "4px";
    img.src = isGk
      ? `https://fantasy.premierleague.com/dist/img/shirts/standard/shirt_${tcode}_1-110.png`
      : `https://fantasy.premierleague.com/dist/img/shirts/standard/shirt_${tcode}-110.png`;
  } else {
    img.onerror = null;
    img.src = FALLBACK_AVATAR;
  }
};

function playerImgHtml(p, cls = "avatar", style = "") {
  const code = p.code || "";
  const tcode = p.team_code || getTeamCode(p.team_id) || "";
  const primary = code
    ? `https://resources.premierleague.com/premierleague25/photos/players/110x140/${code}.png`
    : FALLBACK_AVATAR;
  const stAttr = style ? ` style="${style}"` : "";
  return `<img class="${cls}"${stAttr} src="${esc(primary)}" loading="lazy" data-code="${esc(code)}" data-tcode="${esc(tcode)}" data-gk="${p.pos_id === 1 ? "1" : "0"}" data-step="0" onerror="handlePlayerImgErr(this)" alt="${esc(p.web_name || "")}" />`;
}

function $(id) { return document.getElementById(id); }

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function renderMarkdown(md) {
  const cleaned = String(md ?? "").replace(/\$\$?/g, "");
  const lines = cleaned.split(/\r?\n/);
  let html = "";
  let inList = false;

  const fmtInline = (s) => esc(s)
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, "<code>$1</code>");

  for (const raw of lines) {
    const line = raw.trim();
    if (!line) {
      if (inList) { html += "</ul>"; inList = false; }
      continue;
    }
    if (/^-{3,}$/.test(line) || /^\*{3,}$/.test(line)) {
      if (inList) { html += "</ul>"; inList = false; }
      html += "<hr />";
      continue;
    }
    const hMatch = line.match(/^#{1,4}\s+(.*)$/);
    if (hMatch) {
      if (inList) { html += "</ul>"; inList = false; }
      html += `<h3>${fmtInline(hMatch[1])}</h3>`;
      continue;
    }
    const liMatch = line.match(/^[-*•]\s+(.*)$/);
    if (liMatch) {
      if (!inList) { html += "<ul>"; inList = true; }
      html += `<li>${fmtInline(liMatch[1])}</li>`;
      continue;
    }
    if (inList) { html += "</ul>"; inList = false; }
    html += `<p>${fmtInline(line)}</p>`;
  }
  if (inList) html += "</ul>";
  return `<div class="ai-rich">${html}</div>`;
}

function getGeminiKey() {
  return (localStorage.getItem(STORAGE_KEY_GEMINI) || "").trim();
}

function updateKeyIndicator() {
  const hasKey = !!getGeminiKey() || !!state.fpl?.ai_configured;
  const dot = $("gemini-key-dot");
  if (dot) dot.classList.toggle("connected", hasKey);
}

function showBanner(msg, isError = false) {
  const el = $("status-banner");
  if (!msg) {
    el.classList.add("hidden");
    return;
  }
  el.textContent = msg;
  el.classList.toggle("error", isError);
  el.classList.remove("hidden");
}

function formatNumber(n) {
  return new Intl.NumberFormat("en-US").format(n || 0);
}

function formatTimeAgo(iso) {
  if (!iso) return "";
  const diffSec = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
  if (diffSec < 60) return "الآن";
  const mins = Math.floor(diffSec / 60);
  if (mins < 60) return `قبل ${mins} د`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `قبل ${hrs} س`;
  const days = Math.floor(hrs / 24);
  return `قبل ${days} يوم`;
}

function formatFixtureShort(p) {
  if (p.is_blank) return `<span class="fdr fdr-5">بدون مباراة</span>`;
  return (p.gw_fixtures || [])
    .map((f) => `<span class="fdr fdr-${f.difficulty}">${esc(f.opponent_short)} (${f.is_home ? "أرض" : "خارج"})</span>`)
    .join(" ");
}

function verdictPill(p) {
  const v = p.verdict || "hold";
  const map = {
    buy: { cls: "pill-green", icon: "✅" },
    consider: { cls: "pill-cyan", icon: "👀" },
    hold: { cls: "pill-amber", icon: "🟡" },
    avoid: { cls: "pill-red", icon: "❌" },
  };
  const cfg = map[v] || map.hold;
  return `<span class="pill ${cfg.cls}">${cfg.icon} ${esc(p.verdict_ar || "راقبه")}</span>`;
}

function statusPill(p) {
  if (p.status === "i") return `<span class="pill pill-red">مصاب (${p.chance_of_playing}%)</span>`;
  if (p.status === "s") return `<span class="pill pill-red">موقوف</span>`;
  if (p.status === "d") return `<span class="pill pill-amber">شك (${p.chance_of_playing}%)</span>`;
  if (p.status === "u" || p.status === "n") return `<span class="pill pill-red">غير متاح</span>`;
  return `<span class="pill pill-green">${esc(p.play_tag_ar)}</span>`;
}

/* ---------------- Navigation ---------------- */
function switchTab(tabId) {
  state.activeTab = tabId;
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabId}`));
  document.querySelectorAll(".nav-btn, .mnav-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabId));
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function bindNavigation() {
  document.querySelectorAll("[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  document.querySelectorAll("[data-tab-jump]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tabJump));
  });
  document.querySelectorAll("[data-subtab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.subtab;
      document.querySelectorAll("[data-subtab]").forEach((b) => b.classList.toggle("active", b.dataset.subtab === target));
      document.querySelectorAll(".subtab-panel").forEach((p) => p.classList.toggle("active", p.id === `subtab-${target}`));
    });
  });
  document.querySelectorAll("[data-close-modal]").forEach((el) => {
    el.addEventListener("click", () => $(el.dataset.closeModal).classList.add("hidden"));
  });
}

/* ---------------- Data Fetching ---------------- */
async function loadAllData(force = false) {
  const refreshBtn = $("refresh-btn");
  refreshBtn.disabled = true;
  refreshBtn.textContent = "⏳ جاري التحديث...";
  if (!state.fpl) showBanner("جاري جلب أحدث بيانات الدوري الإنجليزي والفانتزي...");

  try {
    const q = force ? "?refresh=1" : "";
    const [fplRes, newsRes, expRes] = await Promise.all([
      fetch(`/api/fpl${q}`),
      fetch(`/api/news${q}`),
      fetch(`/api/experts${q}`),
    ]);

    if (!fplRes.ok) {
      const err = await fplRes.json().catch(() => ({}));
      throw new Error(err.error || "تعذّر جلب بيانات الفانتزي");
    }

    state.fpl = await fplRes.json();
    if (newsRes.ok) state.news = await newsRes.json();
    if (expRes.ok) state.experts = await expRes.json();

    indexPlayers(state.fpl);
    renderAll();
    showBanner("");
  } catch (err) {
    showBanner(`تنبيه: ${err.message}`, true);
  } finally {
    refreshBtn.disabled = false;
    refreshBtn.textContent = "🔄 تحديث";
  }
}

function indexPlayers(data) {
  state.playerMap.clear();
  const buckets = [
    ...(data.all_players || []),
    ...(data.top_players || []),
    ...(data.captains || []),
    ...(data.differential_captains || []),
    ...(data.injuries || []),
    ...(data.nailed_starters || []),
    ...(data.rotation_risks || []),
    ...(data.differentials || []),
    ...(data.hot_transfers_in || []),
    ...(data.hot_transfers_out || []),
  ];
  const allSquads = data.squads ? [data.squads.experts, ...(data.squads.free_hit_list || []), ...(data.squads.wildcard_list || [])] : [data.experts_squad];
  allSquads.forEach((sq) => {
    if (!sq) return;
    (sq.bench || []).forEach((p) => { if (p && typeof p === "object" && p.id) buckets.push(p); });
    const xi = sq.starting_xi || {};
    ["GKP", "DEF", "MID", "FWD"].forEach((k) => (xi[k] || []).forEach((p) => { if (p && typeof p === "object" && p.id) buckets.push(p); }));
  });
  buckets.forEach((p) => {
    if (p && p.id) state.playerMap.set(p.id, p);
  });
}

/* ---------------- Countdown ---------------- */
function startCountdown(deadlineIso) {
  if (state.countdownTimer) clearInterval(state.countdownTimer);
  if (!deadlineIso) return;
  const target = new Date(deadlineIso).getTime();

  $("deadline-exact").textContent = "الديدلاين: " + new Intl.DateTimeFormat("ar-SA", {
    weekday: "long",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(deadlineIso));

  const tick = () => {
    const diff = target - Date.now();
    if (diff <= 0) {
      $("cd-days").textContent = "00";
      $("cd-hours").textContent = "00";
      $("cd-mins").textContent = "00";
      $("cd-secs").textContent = "00";
      return;
    }
    const d = Math.floor(diff / 86400000);
    const h = Math.floor((diff % 86400000) / 3600000);
    const m = Math.floor((diff % 3600000) / 60000);
    const s = Math.floor((diff % 60000) / 1000);
    $("cd-days").textContent = String(d).padStart(2, "0");
    $("cd-hours").textContent = String(h).padStart(2, "0");
    $("cd-mins").textContent = String(m).padStart(2, "0");
    $("cd-secs").textContent = String(s).padStart(2, "0");
  };
  tick();
  state.countdownTimer = setInterval(tick, 1000);
}

/* ---------------- Rendering ---------------- */
function renderAll() {
  if (!state.fpl) return;
  renderHome();
  renderSquad();
  renderPlayersExplorer();
  renderCaptains();
  renderCleanSheets();
  renderInjuriesTab();
  renderExpertsTab();
  renderTipsTab();
  renderNewsTab();
}

function renderHome() {
  const d = state.fpl;
  const gw = d.gameweek;
  $("gw-header-sub").textContent = `الجولة ${gw.id} • تحديث تلقائي مباشر`;
  $("hero-gw-pill").textContent = `الجولة ${gw.id} (${gw.name})`;
  $("last-updated-label").textContent = `آخر تحديث: ${formatTimeAgo(d.updated_at)}`;
  $("hero-title").textContent = `دليلك الشامل للجولة ${gw.id} في فانتزي الدوري الإنجليزي`;
  $("gw-matches-title").textContent = `🏟️ مباريات الجولة ${gw.id}`;

  startCountdown(gw.deadline_time);

  $("hero-mini-stats").innerHTML = `
    <div><strong style="color:var(--accent)">${gw.current_avg_score || "--"}</strong><div class="muted">متوسط النقاط</div></div>
    <div><strong style="color:var(--gold)">${gw.current_highest_score || "--"}</strong><div class="muted">أعلى نقاط</div></div>
    <div><strong>${formatNumber(gw.total_players_fpl)}</strong><div class="muted">مدرب فانتزي</div></div>
  `;

  const topCap = d.captains[0];
  const topDiff = d.differentials[0];
  const injSum = d.injuries_summary || {};
  $("home-kpis").innerHTML = `
    <div class="kpi-card">
      <div class="kpi-icon">👑</div>
      <div>
        <div class="kpi-val">${topCap ? esc(topCap.web_name) : "--"}</div>
        <div class="kpi-lbl">أفضل كابتن (${topCap ? topCap.projected_score + " نقطة متوقعة" : ""})</div>
      </div>
    </div>
    <div class="kpi-card">
      <div class="kpi-icon">⭐</div>
      <div>
        <div class="kpi-val">${d.experts_squad.projected_points} نقطة</div>
        <div class="kpi-lbl">توقع تشكيلة الخبراء (${d.experts_squad.formation})</div>
      </div>
    </div>
    <div class="kpi-card">
      <div class="kpi-icon">🚑</div>
      <div>
        <div class="kpi-val" style="color:var(--danger)">${injSum.total_flagged || 0} لاعب</div>
        <div class="kpi-lbl">${injSum.injured || 0} مصاب • ${injSum.doubtful || 0} شك • ${injSum.suspended || 0} موقوف</div>
      </div>
    </div>
    <div class="kpi-card">
      <div class="kpi-icon">💎</div>
      <div>
        <div class="kpi-val" style="color:var(--accent-2)">${topDiff ? esc(topDiff.web_name) : "--"}</div>
        <div class="kpi-lbl">دفرنشال الجولة (${topDiff ? topDiff.ownership + "% ملكية" : ""})</div>
      </div>
    </div>
  `;

  // Top 3 captains on home
  $("home-top-captains").innerHTML = (d.captains || []).slice(0, 3).map((p, i) => `
    <div class="list-row" onclick="openPlayerModal(${p.id})">
      <div class="player-mini">
        ${playerImgHtml(p, "avatar")}
        <div>
          <div class="p-name">${i === 0 ? "👑 " : `#${i + 1} `}${esc(p.web_name)} <span class="muted small">(${esc(p.team_ar)})</span></div>
          <div class="p-sub">فورمة ${p.form} • £${p.price}m • ${formatFixtureShort(p)}</div>
        </div>
      </div>
      <div style="text-align:left">
        <span class="pill pill-gold">${p.projected_score} نقطة</span>
      </div>
    </div>
  `).join("");

  // Urgent injuries on home
  $("home-urgent-injuries").innerHTML = (d.injuries || []).slice(0, 4).map((p) => `
    <div class="list-row" onclick="openPlayerModal(${p.id})">
      <div class="player-mini">
        ${playerImgHtml(p, "avatar")}
        <div style="min-width:0">
          <div class="p-name">${esc(p.web_name)} <span class="muted small">(${esc(p.team_ar)} • ${p.ownership}%)</span></div>
          <div class="p-sub" style="white-space:normal">${esc(p.news_ar || p.news || p.status_ar)}</div>
        </div>
      </div>
      ${statusPill(p)}
    </div>
  `).join("");

  // Home tips
  $("home-tips").innerHTML = (d.tips || []).slice(0, 4).map(renderTipCard).join("");

  // Matches
  $("home-matches").innerHTML = (d.gw_matches || []).map((m) => {
    const dt = m.kickoff_time
      ? new Intl.DateTimeFormat("ar-SA", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(new Date(m.kickoff_time))
      : "يُحدد لاحقاً";
    const score = (m.finished || m.started) && m.home_score !== null ? `${m.home_score} - ${m.away_score}` : "VS";
    return `
      <div class="match-card">
        <div class="match-time">${dt}</div>
        <div class="match-teams">
          <div class="m-team">
            <img class="club-badge" src="${esc(m.home.badge)}" alt="" />
            <span>${esc(m.home.ar_name)}</span>
            <span class="fdr fdr-${m.home_fdr}">صعوبة ${m.home_fdr}</span>
          </div>
          <div class="m-vs">${score}</div>
          <div class="m-team">
            <img class="club-badge" src="${esc(m.away.badge)}" alt="" />
            <span>${esc(m.away.ar_name)}</span>
            <span class="fdr fdr-${m.away_fdr}">صعوبة ${m.away_fdr}</span>
          </div>
        </div>
      </div>
    `;
  }).join("");
}

function renderTipCard(t) {
  return `
    <div class="tip-card">
      <div class="tip-cat">${esc(t.category)}</div>
      <div class="tip-title">${esc(t.title)}</div>
      <div class="tip-body">${esc(t.body)}</div>
    </div>
  `;
}

/* ---------------- Experts Squad Pitch ---------------- */
function renderPitchPlayer(p, capId, vcId) {
  const badge = p.id === capId
    ? `<div class="cap-badge c" title="كابتن">C</div>`
    : p.id === vcId
      ? `<div class="cap-badge vc" title="نائب كابتن">V</div>`
      : "";
  const fx = p.gw_fixtures?.[0];
  const fxHtml = p.is_double
    ? `<span class="fdr fdr-1">DGW ×2</span>`
    : fx
      ? `<span class="fdr fdr-${fx.difficulty}">${esc(fx.opponent_short)} (${fx.is_home ? "H" : "A"})</span>`
      : `<span class="fdr fdr-5">BGW</span>`;

  return `
    <div class="pitch-player" onclick="openPlayerModal(${p.id})">
      ${badge}
      ${playerImgHtml(p, "p-photo")}
      <div class="pp-name">${esc(p.web_name)}</div>
      <div class="pp-meta">
        <img class="club-badge" style="width:15px;height:15px" src="${esc(p.team_badge)}" alt="" />
        <span>£${p.price}m</span>
      </div>
      <div style="margin-top:4px">${fxHtml}</div>
      <div class="pp-pts">${p.id === capId ? (p.projected_score * 2).toFixed(1) + " (×2)" : p.projected_score} نقطة</div>
    </div>
  `;
}

function resolveSquadPlayer(item) {
  if (!item) return null;
  if (typeof item === "object") return item;
  return state.playerMap.get(item) || null;
}

function renderSquad() {
  const squads = state.fpl.squads || {};
  const variantBar = $("squad-variant-bar");
  let sq = state.fpl.experts_squad;

  if (state.activeSquadMode === "free_hit") {
    const list = squads.free_hit_list || (squads.free_hit ? [squads.free_hit] : []);
    if (state.activeSquadVariant >= list.length) state.activeSquadVariant = 0;
    sq = list[state.activeSquadVariant] || sq;
    if (variantBar && list.length > 1) {
      variantBar.classList.remove("hidden");
      variantBar.innerHTML = list.map((v, idx) => `
        <button class="variant-btn ${idx === state.activeSquadVariant ? "active" : ""}" onclick="selectSquadVariant(${idx})">
          ${esc(v.short_tab || `فري هيت #${idx + 1}`)} • ${v.formation} (${v.projected_points} ن)
        </button>
      `).join("");
    } else if (variantBar) {
      variantBar.classList.add("hidden");
    }
  } else if (state.activeSquadMode === "wildcard") {
    const list = squads.wildcard_list || (squads.wildcard ? [squads.wildcard] : []);
    if (state.activeSquadVariant >= list.length) state.activeSquadVariant = 0;
    sq = list[state.activeSquadVariant] || sq;
    if (variantBar && list.length > 1) {
      variantBar.classList.remove("hidden");
      variantBar.innerHTML = list.map((v, idx) => `
        <button class="variant-btn ${idx === state.activeSquadVariant ? "active" : ""}" onclick="selectSquadVariant(${idx})">
          ${esc(v.short_tab || `وايلد كارد #${idx + 1}`)} • ${v.formation} (صعوبة ${v.avg_fdr_5})
        </button>
      `).join("");
    } else if (variantBar) {
      variantBar.classList.add("hidden");
    }
  } else {
    sq = squads.experts || state.fpl.experts_squad;
    if (variantBar) variantBar.classList.add("hidden");
  }

  if (!sq) return;

  const modeIcons = { experts: "⭐", free_hit: "⚡", wildcard: "🃏" };
  $("squad-title").textContent = `${modeIcons[state.activeSquadMode] || "⭐"} ${sq.title_ar || "تشكيلة الخبراء المثالية"}`;
  $("squad-subtitle").textContent = sq.subtitle_ar || "";

  const extraPill = state.activeSquadMode === "free_hit"
    ? `<span class="pill pill-cyan">قيمة الأساسيين: £${sq.xi_cost || sq.total_cost}m</span>`
    : state.activeSquadMode === "wildcard"
      ? `<span class="pill pill-cyan">صعوبة 5 جولات: ${sq.avg_fdr_5 || "--"}/5</span>`
      : `<span class="pill pill-cyan">التكلفة: £${sq.total_cost}m</span>`;

  $("squad-meta-pills").innerHTML = `
    <span class="pill pill-green">الخطة: ${esc(sq.formation)}</span>
    ${extraPill}
    <span class="pill pill-purple">الإجمالي: £${sq.total_cost}m (بنك £${sq.bank}m)</span>
    <span class="pill pill-gold">المتوقع للجولة: ${sq.projected_points} نقطة</span>
  `;

  $("bench-label").textContent = state.activeSquadMode === "free_hit"
    ? "دكة بدلاء اقتصادية (لتوفير أعلى ميزانية للـ 11 الأساسيين)"
    : state.activeSquadMode === "wildcard"
      ? "دكة بدلاء قوية (لاعبون أساسيون للمداورة في الـ 5 جولات القادمة)"
      : "دكة البدلاء (مرتّبة بالأولوية)";

  const rows = ["GKP", "DEF", "MID", "FWD"];
  $("pitch-rows").innerHTML = rows.map((pos) => `
    <div class="pitch-row">
      ${(sq.starting_xi[pos] || []).map(resolveSquadPlayer).filter(Boolean).map((p) => renderPitchPlayer(p, sq.captain_id, sq.vice_captain_id)).join("")}
    </div>
  `).join("");

  $("bench-row").innerHTML = (sq.bench || []).map(resolveSquadPlayer).filter(Boolean).map((p) => renderPitchPlayer(p, null, null)).join("");
}

window.selectSquadVariant = function (idx) {
  state.activeSquadVariant = idx;
  renderSquad();
};

/* ---------------- All Players Explorer ---------------- */
function renderPlayersExplorer() {
  const d = state.fpl;
  if (!d) return;
  const all = d.all_players || d.top_players || [];
  $("players-total-pill").textContent = `${all.length} لاعب محدث لحظياً`;

  const clubSel = $("pl-club-filter");
  if (clubSel && clubSel.options.length <= 1) {
    (d.teams || []).forEach((t) => {
      const opt = document.createElement("option");
      opt.value = String(t.id);
      opt.textContent = t.ar_name;
      clubSel.appendChild(opt);
    });
  }

  const q = ($("pl-search")?.value || "").trim().toLowerCase();
  const pos = $("pl-pos-filter")?.value || "all";
  const club = $("pl-club-filter")?.value || "all";
  const maxPrice = $("pl-price-filter")?.value || "all";
  const verdict = $("pl-verdict-filter")?.value || "all";
  const sortBy = $("pl-sort")?.value || "rating";

  let list = all.filter((p) => {
    if (pos !== "all" && String(p.pos_id) !== pos) return false;
    if (club !== "all" && String(p.team_id) !== club) return false;
    if (maxPrice !== "all" && p.price > parseFloat(maxPrice) + 0.001) return false;
    if (verdict !== "all" && p.verdict !== verdict) return false;
    if (q) {
      const hay = `${p.web_name} ${p.full_name} ${p.team_name} ${p.team_short} ${p.team_ar} ${p.pos_ar}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const sorters = {
    rating: (a, b) => (b.rating_10 - a.rating_10) || (b.projected_score - a.projected_score),
    projected: (a, b) => b.projected_score - a.projected_score,
    points: (a, b) => b.total_points - a.total_points,
    form: (a, b) => b.form - a.form,
    ownership: (a, b) => b.ownership - a.ownership,
    price_asc: (a, b) => (a.price - b.price) || (b.rating_10 - a.rating_10),
    price_desc: (a, b) => (b.price - a.price) || (b.rating_10 - a.rating_10),
  };
  list.sort(sorters[sortBy] || sorters.rating);

  const visible = list.slice(0, state.playersLimit);
  $("pl-shown-count").textContent = `عرض ${visible.length} من أصل ${list.length} لاعب`;
  const loadMoreBtn = $("pl-load-more");
  if (loadMoreBtn) loadMoreBtn.classList.toggle("hidden", visible.length >= list.length);

  if (!visible.length) {
    $("all-players-grid").innerHTML = `<div class="card muted">لا يوجد لاعبون مطابقون للفلاتر المحددة.</div>`;
    return;
  }

  $("all-players-grid").innerHTML = visible.map((p) => {
    const fxs = (p.upcoming_fixtures || []).slice(0, 5).map((f) => {
      const badge = f.opponent_badge || getTeamBadgeByShort(f.opponent_short);
      return `<span class="fdr fdr-${f.difficulty} fdr-chip" style="padding:2px 6px;font-size:0.68rem">${badge ? `<img class="fdr-badge" style="width:14px;height:14px" src="${esc(badge)}" alt="" loading="lazy" />` : ""}<span>${esc(f.opponent_short)} (${f.is_home ? "أرض" : "خارج"})</span></span>`;
    }).join("");
    const topReason = (p.verdict_reasons || [])[0] || "";
    return `
      <div class="explorer-card" onclick="openPlayerModal(${p.id})">
        <div class="exp-top">
          <div class="player-mini">
            ${playerImgHtml(p, "avatar")}
            <div style="min-width:0">
              <div class="p-name">${esc(p.web_name)} <span class="muted small">£${p.price}m</span></div>
              <div class="p-sub">
                <img class="club-badge" style="width:15px;height:15px" src="${esc(p.team_badge)}" alt="" />
                ${esc(p.team_ar)} • ${esc(p.pos_ar)} • ملكية ${p.ownership}%
              </div>
            </div>
          </div>
          <div class="rating-badge rating-${esc(p.verdict || "hold")}" title="تقييم اللاعب">
            <strong>${p.rating_10 ?? "--"}</strong>
            <small>/ 10</small>
          </div>
        </div>

        <div class="exp-stats">
          <div class="exp-stat"><b>${p.total_points}</b><span>النقاط</span></div>
          <div class="exp-stat"><b>${p.form}</b><span>الفورمة</span></div>
          <div class="exp-stat"><b style="color:var(--accent)">${p.projected_score}</b><span>توقع GW</span></div>
          <div class="exp-stat"><b>${p.xgi}</b><span>xGI</span></div>
        </div>

        <div class="exp-fixtures">
          <span class="muted" style="font-size:0.72rem;margin-left:3px">المباريات:</span>
          ${fxs || '<span class="muted small">--</span>'}
        </div>

        <div class="exp-verdict-row">
          ${verdictPill(p)}
          <span class="muted" style="font-size:0.74rem">${p.play_probability}% مشاركة</span>
        </div>
        ${topReason ? `<div class="exp-reason">💡 ${esc(topReason)}</div>` : ""}
      </div>
    `;
  }).join("");
}

/* ---------------- Captains Tab ---------------- */
function renderCaptains() {
  const caps = state.fpl.captains || [];
  const maxScore = Math.max(1, ...(caps.map((c) => c.captain_score) || [10]));

  $("captains-podium").innerHTML = caps.map((p, idx) => {
    const pct = Math.min(100, Math.round((p.captain_score / maxScore) * 100));
    return `
      <div class="captain-card ${idx === 0 ? "rank-1" : ""}" onclick="openPlayerModal(${p.id})">
        <div class="rank-tag">${idx === 0 ? "👑 الخيار #1" : `المركز #${idx + 1}`}</div>
        <div class="player-mini">
          ${playerImgHtml(p, "avatar", "width:56px;height:56px")}
          <div>
            <div class="p-name" style="font-size:1.05rem">${esc(p.web_name)}</div>
            <div class="p-sub">${esc(p.team_ar)} • ${esc(p.pos_ar)} • £${p.price}m • ملكية ${p.ownership}%</div>
            <div style="margin-top:5px">${formatFixtureShort(p)} ${p.penalties ? '<span class="pill pill-cyan">ركلات جزاء</span>' : ""}</div>
          </div>
        </div>
        <div class="score-bar-wrap">
          <div class="score-bar-head">
            <span>تقييم الكبتنة الذكي</span>
            <strong style="color:var(--gold)">${p.projected_score} نقطة متوقعة</strong>
          </div>
          <div class="score-bar"><div class="score-bar-fill" style="width:${pct}%"></div></div>
        </div>
        <ul class="cap-reasons">
          ${(p.captain_reasons || []).map((r) => `<li>${esc(r)}</li>`).join("")}
        </ul>
      </div>
    `;
  }).join("");

  $("diff-captains-grid").innerHTML = (state.fpl.differential_captains || []).map((p) => `
    <div class="inj-card" onclick="openPlayerModal(${p.id})">
      <div class="player-mini">
        ${playerImgHtml(p, "avatar")}
        <div>
          <div class="p-name">${esc(p.web_name)}</div>
          <div class="p-sub">${esc(p.team_ar)} • ملكية ${p.ownership}% فقط</div>
        </div>
      </div>
      <div style="margin-top:10px;display:flex;justify-content:space-between;align-items:center">
        ${formatFixtureShort(p)}
        <span class="pill pill-purple">${p.projected_score} نقطة</span>
      </div>
      <div class="muted small mt-8">${esc((p.captain_reasons || [])[0] || "")}</div>
    </div>
  `).join("");
}

/* ---------------- Clean Sheets Tab ---------------- */
function renderCleanSheets() {
  const teams = state.fpl?.clean_sheet_teams || [];
  const players = state.fpl?.clean_sheet_players || [];

  $("cs-teams-grid").innerHTML = teams.slice(0, 12).map((t) => `
    <div class="cs-team-card">
      <div class="cs-team-head">
        <div style="display:flex;align-items:center;gap:7px;font-weight:800;font-size:0.9rem">
          <img class="club-badge" src="${esc(t.badge)}" alt="" />
          <span>${esc(t.ar_name)}</span>
        </div>
        <span class="cs-pct-pill">${t.cs_prob}%</span>
      </div>
      <div class="cs-bar"><div class="cs-bar-fill" style="width:${Math.min(100, t.cs_prob * 1.45)}%"></div></div>
      <div style="display:flex;justify-content:space-between;align-items:center;font-size:0.76rem;color:var(--muted)">
        <span style="display:inline-flex;align-items:center;gap:4px">
          ضد ${t.opponent_badge ? `<img class="club-badge" style="width:16px;height:16px" src="${esc(t.opponent_badge)}" alt="" />` : ""} ${esc(t.opponent_ar)}
        </span>
        <span class="fdr fdr-${t.difficulty}">${t.is_home ? "أرضه" : "خارج"}</span>
      </div>
    </div>
  `).join("");

  const filtered = state.activeCsPos === "all"
    ? players
    : players.filter((p) => String(p.pos_id) === state.activeCsPos);

  $("cs-players-grid").innerHTML = filtered.map((p) => `
    <div class="inj-card" onclick="openPlayerModal(${p.id})">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
        <div class="player-mini">
          ${playerImgHtml(p, "avatar")}
          <div>
            <div class="p-name">${esc(p.web_name)} <span class="muted small">£${p.price}m</span></div>
            <div class="p-sub">${esc(p.team_ar)} • ${esc(p.pos_ar)} • ملكية ${p.ownership}%</div>
          </div>
        </div>
        <span class="cs-pct-pill">${p.cs_prob}% CS</span>
      </div>
      <div style="margin-top:10px;display:flex;justify-content:space-between;align-items:center;font-size:0.78rem">
        <span>كلين شيت الموسم: <strong>${p.clean_sheets}</strong> • xGI: <strong>${p.xgi}</strong></span>
        ${formatFixtureShort(p)}
      </div>
      <div style="margin-top:8px;display:flex;justify-content:space-between;align-items:center">
        ${verdictPill(p)}
        <span class="pill pill-green">${p.projected_score} نقطة متوقعة</span>
      </div>
    </div>
  `).join("");
}

/* ---------------- Real Experts Opinions & World Top 10 ---------------- */
function renderExpertsTab() {
  const exp = state.experts;
  if (!exp) {
    $("world-consensus-box").innerHTML = `<div class="muted">جاري جلب بيانات أوائل العالم والخبراء الحقيقيين...</div>`;
    return;
  }

  const wt = exp.world_top || {};
  $("world-top-gw-pill").textContent = `إحصائيات أوائل العالم — جولة ${wt.gw || state.fpl?.gameweek?.id || ""}`;

  const topCapsHtml = (wt.top_captains || []).map((c) => `
    <div class="c-player-chip" onclick="openPlayerModal(${c.id})">
      ${playerImgHtml(c, "")}
      <div>
        <strong>${esc(c.web_name)}</strong>
        <div class="muted" style="font-size:0.7rem">${c.count}/10 مدربين (${c.pct}%)</div>
      </div>
    </div>
  `).join("");

  const mostOwnedHtml = (wt.most_owned || []).slice(0, 10).map((p) => `
    <div class="c-player-chip" onclick="openPlayerModal(${p.id})">
      ${playerImgHtml(p, "")}
      <div>
        <strong>${esc(p.web_name)}</strong>
        <div class="muted" style="font-size:0.7rem">${esc(p.team_ar)} • ${p.pct}%</div>
      </div>
    </div>
  `).join("");

  $("world-consensus-box").innerHTML = `
    <div class="consensus-box">
      <div class="label">👑 كابتن أوائل العالم العشرة:</div>
      <div class="consensus-players-row">${topCapsHtml || '<span class="muted small">لا توجد بيانات كبتنة بعد</span>'}</div>
    </div>
    <div class="consensus-box">
      <div class="label">⭐ أكثر اللاعبين تواجداً في تشكيلات أوائل العالم:</div>
      <div class="consensus-players-row">${mostOwnedHtml || '<span class="muted small">لا توجد بيانات بعد</span>'}</div>
    </div>
  `;

  const mgrs = wt.managers || [];
  if (mgrs.length) {
    $("world-top-table").innerHTML = `
      <thead>
        <tr>
          <th>الترتيب العالمي</th>
          <th>المدرب الحقيقي</th>
          <th>اسم الفريق</th>
          <th>الكابتن</th>
          <th>إجمالي النقاط</th>
        </tr>
      </thead>
      <tbody>
        ${mgrs.map((m) => `
          <tr>
            <td><span class="pill pill-gold">#${m.rank}</span></td>
            <td><strong>${esc(m.manager_name)}</strong></td>
            <td class="muted">${esc(m.team_name)}</td>
            <td>${m.captain_id ? `<button class="link-btn" onclick="openPlayerModal(${m.captain_id})">👑 ${esc(m.captain_name)}</button>` : "--"}</td>
            <td><strong style="color:var(--accent)">${formatNumber(m.total_points)}</strong></td>
          </tr>
        `).join("")}
      </tbody>
    `;
  } else {
    $("world-top-table").innerHTML = `<tbody><tr><td class="muted">تعذّر جلب جدول أوائل العالم حالياً.</td></tr></tbody>`;
  }

  // Real Expert Articles
  const articles = exp.articles || [];
  const filtered = state.activeExpertsTopic === "all"
    ? articles
    : articles.filter((a) => a.topic === state.activeExpertsTopic);

  if (!filtered.length) {
    $("experts-articles-grid").innerHTML = `<div class="card muted">لا توجد مقالات خبراء في هذا التصنيف حالياً.</div>`;
    return;
  }

  $("experts-articles-grid").innerHTML = filtered.map((a) => {
    const origIdx = articles.indexOf(a) + 1;
    const tr = state.expertsTranslated[origIdx];
    return `
      <article class="news-card">
        <div class="news-body">
          <div class="news-meta">
            <span class="pill pill-purple">${esc(a.topic)}</span>
            <span>${esc(a.source_ar)} • ${formatTimeAgo(a.published_at)}</span>
          </div>
          <div class="author-badge">✍️ الخبير: ${esc(a.author)} <span class="muted">(${esc(a.tier)})</span></div>
          <a class="news-title" href="${esc(a.link)}" target="_blank" rel="noopener">
            ${tr ? esc(tr.title_ar) : esc(a.title)}
          </a>
          <p class="news-summary">${tr ? esc(tr.summary_ar) : esc(a.summary)}</p>
          ${tr?.takeaway ? `<div class="news-impact">💡 خلاصة رأي الخبير: ${esc(tr.takeaway)}</div>` : ""}
        </div>
      </article>
    `;
  }).join("");
}

/* ---------------- Injuries & Starters Tab ---------------- */
function renderInjuriesTab() {
  const d = state.fpl;
  $("cnt-inj").textContent = (d.injuries || []).length;

  // Populate clubs select once
  const clubSel = $("inj-club-filter");
  if (clubSel.options.length <= 1) {
    (d.teams || []).forEach((t) => {
      const opt = document.createElement("option");
      opt.value = String(t.id);
      opt.textContent = t.ar_name;
      clubSel.appendChild(opt);
    });
  }

  renderFilteredInjuries();

  const playerAvailabilityCard = (p, isWarn = false) => `
    <div class="inj-card" onclick="openPlayerModal(${p.id})">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
        <div class="player-mini">
          ${playerImgHtml(p, "avatar")}
          <div>
            <div class="p-name">${esc(p.web_name)}</div>
            <div class="p-sub">${esc(p.team_ar)} • ${esc(p.pos_ar)} • £${p.price}m</div>
          </div>
        </div>
        <span class="pill ${isWarn ? "pill-amber" : "pill-green"}">${p.play_probability}%</span>
      </div>
      <div style="margin-top:10px;display:flex;justify-content:space-between;align-items:center;font-size:0.8rem">
        <span>${esc(p.play_tag_ar)} (${p.starts} أساسي / ${p.minutes} د)</span>
        ${formatFixtureShort(p)}
      </div>
      ${p.news_ar ? `<div class="inj-news-ar">${esc(p.news_ar)}</div>` : ""}
    </div>
  `;

  $("nailed-grid").innerHTML = (d.nailed_starters || []).map((p) => playerAvailabilityCard(p, false)).join("");
  $("rotation-grid").innerHTML = (d.rotation_risks || []).map((p) => playerAvailabilityCard(p, true)).join("");
}

function renderFilteredInjuries() {
  if (!state.fpl) return;
  const q = ($("inj-search").value || "").trim().toLowerCase();
  const club = $("inj-club-filter").value;
  const st = $("inj-status-filter").value;

  const filtered = (state.fpl.injuries || []).filter((p) => {
    if (club !== "all" && String(p.team_id) !== club) return false;
    if (st !== "all" && p.status !== st) return false;
    if (q) {
      const hay = `${p.web_name} ${p.full_name} ${p.team_name} ${p.team_ar} ${p.news} ${p.news_ar}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  if (!filtered.length) {
    $("injuries-list").innerHTML = `<div class="card muted">لا توجد نتائج مطابقة للفلتر المحدد.</div>`;
    return;
  }

  $("injuries-list").innerHTML = filtered.map((p) => `
    <div class="inj-card" onclick="openPlayerModal(${p.id})">
      <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px">
        <div class="player-mini">
          ${playerImgHtml(p, "avatar")}
          <div>
            <div class="p-name">${esc(p.web_name)}</div>
            <div class="p-sub">${esc(p.team_ar)} • £${p.price}m • ملكية ${p.ownership}%</div>
          </div>
        </div>
        ${statusPill(p)}
      </div>
      <div class="inj-news-ar">${esc(p.news_ar || p.status_ar)}</div>
      ${p.news ? `<div class="inj-news-en">${esc(p.news)}</div>` : ""}
    </div>
  `).join("");
}

/* ---------------- Tips & Fixture Ticker ---------------- */
function renderTipsTab() {
  const d = state.fpl;
  $("tips-full-grid").innerHTML = (d.tips || []).map(renderTipCard).join("");

  $("differentials-grid").innerHTML = (d.differentials || []).map((p) => `
    <div class="inj-card" onclick="openPlayerModal(${p.id})">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <div class="player-mini">
          ${playerImgHtml(p, "avatar")}
          <div>
            <div class="p-name">${esc(p.web_name)}</div>
            <div class="p-sub">${esc(p.team_ar)} • ${esc(p.pos_ar)} • £${p.price}m</div>
          </div>
        </div>
        <span class="pill pill-cyan">ملكية ${p.ownership}%</span>
      </div>
      <div style="margin-top:10px;display:flex;justify-content:space-between;align-items:center">
        ${formatFixtureShort(p)}
        <span class="pill pill-green">${p.projected_score} نقطة متوقعة</span>
      </div>
    </div>
  `).join("");

  const transferRow = (p, isIn) => `
    <div class="list-row" onclick="openPlayerModal(${p.id})">
      <div class="player-mini">
        ${playerImgHtml(p, "avatar")}
        <div>
          <div class="p-name">${esc(p.web_name)} <span class="muted small">(${esc(p.team_ar)})</span></div>
          <div class="p-sub">£${p.price}m • فورمة ${p.form} • ${formatFixtureShort(p)}</div>
        </div>
      </div>
      <span class="pill ${isIn ? "pill-green" : "pill-red"}">${isIn ? "+" : "-"}${formatNumber(isIn ? p.transfers_in : p.transfers_out)}</span>
    </div>
  `;

  $("transfers-in-list").innerHTML = (d.hot_transfers_in || []).slice(0, 7).map((p) => transferRow(p, true)).join("");
  $("transfers-out-list").innerHTML = (d.hot_transfers_out || []).slice(0, 7).map((p) => transferRow(p, false)).join("");

  // Fixture Ticker Table
  const EXTRA_AR = { "Hull City": "هال سيتي", "Coventry City": "كوفنتري سيتي" };
  const gwId = d.gameweek.id;
  const gws = [gwId, gwId + 1, gwId + 2, gwId + 3, gwId + 4];
  const thead = `<thead><tr><th>النادي</th><th>متوسط الصعوبة</th>${gws.map((g) => `<th>جولة ${g}</th>`).join("")}</tr></thead>`;
  const tbody = (d.fixture_ticker || []).map((t) => {
    const clubLabel = EXTRA_AR[t.ar_name] || t.ar_name;
    const cells = gws.map((g) => {
      const fxs = (t.fixtures || []).filter((x) => x.event === g);
      if (!fxs.length) return `<td><span class="fdr fdr-5">بدون مباراة</span></td>`;
      return `<td>${fxs.map((f) => {
        const badge = f.opponent_badge || getTeamBadgeByShort(f.opponent_short);
        const oppName = EXTRA_AR[f.opponent_ar] || f.opponent_ar || f.opponent_short;
        return `<span class="fdr fdr-${f.difficulty} fdr-chip" style="margin:2px" title="${esc(oppName)}">${badge ? `<img class="fdr-badge" src="${esc(badge)}" alt="${esc(oppName)}" loading="lazy" />` : ""}<span>${esc(f.opponent_short)} (${f.is_home ? "أرض" : "خارج"})</span></span>`;
      }).join("<br>")}</td>`;
    }).join("");
    return `
      <tr>
        <td><img class="club-badge" src="${esc(t.badge)}" alt="" /> ${esc(clubLabel)}</td>
        <td><strong>${t.avg_fdr_5}</strong></td>
        ${cells}
      </tr>
    `;
  }).join("");

  $("ticker-table").innerHTML = thead + `<tbody>${tbody}</tbody>`;
}

/* ---------------- News Tab ---------------- */
function renderNewsTab() {
  const articles = state.news?.articles || [];
  const filtered = state.activeNewsTag === "all"
    ? articles
    : articles.filter((a) => a.tag === state.activeNewsTag);

  if (!filtered.length) {
    $("news-grid").innerHTML = `<div class="card muted">لا توجد أخبار متوفرة في هذا التصنيف حالياً.</div>`;
    return;
  }

  $("news-grid").innerHTML = filtered.map((a) => {
    const origIdx = articles.indexOf(a) + 1;
    const tr = state.newsTranslated[origIdx];
    return `
      <article class="news-card">
        ${a.image ? `<img class="news-thumb" src="${esc(a.image)}" loading="lazy" alt="" onerror="this.remove()" />` : ""}
        <div class="news-body">
          <div class="news-meta">
            <span class="pill pill-cyan">${esc(a.tag)}</span>
            <span>${esc(a.source_ar)} • ${formatTimeAgo(a.published_at)}</span>
          </div>
          <a class="news-title" href="${esc(a.link)}" target="_blank" rel="noopener">
            ${tr ? esc(tr.title_ar) : esc(a.title)}
          </a>
          <p class="news-summary">${tr ? esc(tr.summary_ar) : esc(a.summary)}</p>
          ${tr?.fpl_impact ? `<div class="news-impact">⚽ تأثير الفانتزي: ${esc(tr.fpl_impact)}</div>` : ""}
        </div>
      </article>
    `;
  }).join("");
}

function getTeamBadgeByShort(shortName) {
  const teams = state.fpl?.teams || [];
  const t = teams.find((x) => x.short_name === shortName);
  return t ? t.badge : "";
}

/* ---------------- Player Modal ---------------- */
window.openPlayerModal = function (playerId) {
  const p = state.playerMap.get(playerId);
  if (!p) return;
  const upcomingHtml = (p.upcoming_fixtures || []).slice(0, 5).map((f) => {
    const badge = f.opponent_badge || getTeamBadgeByShort(f.opponent_short);
    const locCls = f.is_home ? "home" : "away";
    const locTxt = f.is_home ? "أرضه" : "خارج";
    return `
      <div class="mfx-card mfx-fdr-${f.difficulty}">
        <span class="mfx-gw">جولة ${f.event}</span>
        ${badge ? `<img class="mfx-badge" src="${esc(badge)}" alt="${esc(f.opponent_ar)}" loading="lazy" />` : ""}
        <span class="mfx-team">${esc(f.opponent_ar || f.opponent_short)}</span>
        <span class="mfx-loc ${locCls}">${locTxt}</span>
        <span class="fdr fdr-${f.difficulty}" style="font-size:0.64rem;padding:1px 6px">صعوبة ${f.difficulty}</span>
      </div>
    `;
  }).join("");

  const reasonsHtml = (p.verdict_reasons || []).map((r) => `<li>${esc(r)}</li>`).join("");

  $("player-modal-body").innerHTML = `
    <div class="player-mini" style="gap:14px">
      ${playerImgHtml(p, "avatar", "width:74px;height:86px;border-radius:14px")}
      <div>
        <h3 style="font-size:1.25rem">${esc(p.full_name || p.web_name)}</h3>
        <div class="muted">${esc(p.team_ar)} • ${esc(p.pos_ar)} • السعر £${p.price}m</div>
        <div style="margin-top:8px;display:flex;flex-wrap:wrap;gap:6px">
          ${statusPill(p)}
          <span class="pill pill-cyan">احتمالية المشاركة: ${p.play_probability}%</span>
          ${p.penalties ? '<span class="pill pill-gold">مسدد ركلات الجزاء</span>' : ""}
          ${p.set_pieces ? '<span class="pill pill-purple">ركلات ثابتة</span>' : ""}
        </div>
      </div>
    </div>

    <div class="verdict-box verdict-${esc(p.verdict || "hold")}">
      <div class="verdict-head">
        <span>قرار الشراء (جيبه ولا لا؟): ${verdictPill(p)}</span>
        <span class="pill pill-gold">التقييم: ${p.rating_10 ?? "--"} / 10</span>
      </div>
      ${reasonsHtml ? `<ul class="cap-reasons" style="margin-top:4px">${reasonsHtml}</ul>` : ""}
    </div>

    ${p.news ? `<div class="info-strip warn mt-16"><strong>آخر خبر طبي/إداري:</strong> ${esc(p.news_ar)}<div class="inj-news-en">${esc(p.news)}</div></div>` : ""}

    <div class="modal-stats-grid">
      <div class="stat-box"><strong>${p.projected_score}</strong><span>توقع الجولة القادمة</span></div>
      <div class="stat-box"><strong>${p.total_points}</strong><span>إجمالي النقاط</span></div>
      <div class="stat-box"><strong>${p.form}</strong><span>الفورمة الحالية</span></div>
      <div class="stat-box"><strong>${p.goals} / ${p.assists}</strong><span>أهداف / صناعة</span></div>
      <div class="stat-box"><strong>${p.xgi}</strong><span>إجمالي xGI</span></div>
      <div class="stat-box"><strong>${p.ownership}%</strong><span>نسبة الملكية</span></div>
      <div class="stat-box"><strong>${p.minutes} د</strong><span>الدقائق (${p.starts} أساسي)</span></div>
      <div class="stat-box"><strong>${p.clean_sheets}</strong><span>كلين شيت</span></div>
      <div class="stat-box"><strong>${p.fdr_5}/5</strong><span>صعوبة 5 جولات</span></div>
    </div>

    <div class="mt-16">
      <div class="label">🏟️ المباريات الـ 5 القادمة:</div>
      ${upcomingHtml ? `<div class="modal-fixtures-grid">${upcomingHtml}</div>` : '<span class="muted">لا توجد مباريات مجدولة</span>'}
    </div>
  `;
  $("player-modal").classList.remove("hidden");
};

/* ---------------- Gemini AI Actions ---------------- */
async function callAI(action, question = "", history = []) {
  const res = await fetch("/api/ai", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, question, history }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || "تعذّر الاتصال بخبير الذكاء الاصطناعي حالياً");
  }
  return data;
}

function bindEvents() {
  $("refresh-btn").addEventListener("click", () => loadAllData(true));

  // Home shortcut straight to Clean Sheets sub-tab
  $("jump-cs-btn")?.addEventListener("click", () => {
    switchTab("captains");
    document.querySelectorAll("[data-cap-sub]").forEach((b) => b.classList.toggle("active", b.dataset.capSub === "cs-main"));
    document.querySelectorAll(".cap-sub-panel").forEach((p) => p.classList.toggle("active", p.id === "cap-sub-cs-main"));
  });

  // Captains / Clean Sheets sub-tab switcher
  document.querySelectorAll("[data-cap-sub]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.capSub;
      document.querySelectorAll("[data-cap-sub]").forEach((b) => b.classList.toggle("active", b.dataset.capSub === target));
      document.querySelectorAll(".cap-sub-panel").forEach((p) => p.classList.toggle("active", p.id === `cap-sub-${target}`));
    });
  });

  // Clean Sheets position filter
  document.querySelectorAll("#cs-pos-filters .chip").forEach((c) => {
    c.addEventListener("click", () => {
      state.activeCsPos = c.dataset.csPos;
      document.querySelectorAll("#cs-pos-filters .chip").forEach((x) => x.classList.toggle("active", x === c));
      renderCleanSheets();
    });
  });

  // Tips / News sub-tab switcher
  document.querySelectorAll("[data-tips-sub]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.tipsSub;
      document.querySelectorAll("[data-tips-sub]").forEach((b) => b.classList.toggle("active", b.dataset.tipsSub === target));
      document.querySelectorAll(".tips-sub-panel").forEach((p) => p.classList.toggle("active", p.id === `tips-sub-${target}`));
    });
  });

  // Experts topic filter
  document.querySelectorAll("#experts-topic-filters .chip").forEach((c) => {
    c.addEventListener("click", () => {
      state.activeExpertsTopic = c.dataset.topic;
      document.querySelectorAll("#experts-topic-filters .chip").forEach((x) => x.classList.toggle("active", x === c));
      renderExpertsTab();
    });
  });

  // Translate Experts articles via Gemini
  $("translate-experts-btn")?.addEventListener("click", async () => {
    const btn = $("translate-experts-btn");
    const st = $("experts-translate-status");
    btn.disabled = true;
    btn.textContent = "⏳ جاري تلخيص آراء الخبراء...";
    st.classList.add("hidden");
    try {
      const res = await callAI("translate_experts");
      if (Array.isArray(res.items) && res.items.length) {
        res.items.forEach((item) => { state.expertsTranslated[item.index] = item; });
        renderExpertsTab();
        st.textContent = `✅ تم ترجمة وتلخيص ${res.items.length} رأياً ومقالاً لخبراء الفانتزي!`;
        st.classList.remove("error", "hidden");
      }
    } catch (err) {
      st.textContent = err.message;
      st.classList.add("error");
      st.classList.remove("hidden");
    } finally {
      btn.disabled = false;
      btn.textContent = "✨ ترجم ولخّص آراء الخبراء للعربي";
    }
  });

  $("inj-search").addEventListener("input", renderFilteredInjuries);
  $("inj-club-filter").addEventListener("change", renderFilteredInjuries);
  $("inj-status-filter").addEventListener("change", renderFilteredInjuries);

  // Squad Mode Switcher (Experts / Free Hit / Wildcard)
  document.querySelectorAll("[data-squad-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.activeSquadMode = btn.dataset.squadMode;
      state.activeSquadVariant = 0;
      document.querySelectorAll("[data-squad-mode]").forEach((b) => b.classList.toggle("active", b === btn));
      renderSquad();
    });
  });

  // All Players Explorer Filters
  const resetPlayersAndRender = () => {
    state.playersLimit = 36;
    renderPlayersExplorer();
  };
  ["pl-search"].forEach((id) => $(id)?.addEventListener("input", resetPlayersAndRender));
  ["pl-pos-filter", "pl-club-filter", "pl-price-filter", "pl-verdict-filter", "pl-sort"].forEach((id) =>
    $(id)?.addEventListener("change", resetPlayersAndRender)
  );
  $("pl-load-more")?.addEventListener("click", () => {
    state.playersLimit += 48;
    renderPlayersExplorer();
  });
  $("pl-reset-btn")?.addEventListener("click", () => {
    $("pl-search").value = "";
    $("pl-pos-filter").value = "all";
    $("pl-club-filter").value = "all";
    $("pl-price-filter").value = "all";
    $("pl-verdict-filter").value = "all";
    $("pl-sort").value = "rating";
    resetPlayersAndRender();
  });

  document.querySelectorAll("#news-tag-filters .chip").forEach((c) => {
    c.addEventListener("click", () => {
      state.activeNewsTag = c.dataset.tag;
      document.querySelectorAll("#news-tag-filters .chip").forEach((x) => x.classList.toggle("active", x === c));
      renderNewsTab();
    });
  });

  // Translate News via Gemini
  $("translate-news-btn").addEventListener("click", async () => {
    const btn = $("translate-news-btn");
    const st = $("news-translate-status");
    btn.disabled = true;
    btn.textContent = "⏳ جاري الترجمة والتلخيص...";
    st.classList.add("hidden");
    try {
      const res = await callAI("translate_news");
      if (Array.isArray(res.items) && res.items.length) {
        res.items.forEach((item) => {
          state.newsTranslated[item.index] = item;
        });
        renderNewsTab();
        st.textContent = `✅ تم ترجمة وتلخيص ${res.items.length} خبراً مع تحليل تأثيرها على الفانتزي!`;
        st.classList.remove("error", "hidden");
      } else if (res.text) {
        st.textContent = res.text;
        st.classList.remove("error", "hidden");
      }
    } catch (err) {
      st.textContent = err.message;
      st.classList.add("error");
      st.classList.remove("hidden");
    } finally {
      btn.disabled = false;
      btn.textContent = "✨ ترجم ولخّص الأخبار للعربي بـ Gemini";
    }
  });

  // Generate AI Briefing
  $("gen-briefing-btn").addEventListener("click", async () => {
    const btn = $("gen-briefing-btn");
    const out = $("ai-briefing-output");
    btn.disabled = true;
    btn.textContent = "⏳ جاري التحليل...";
    out.textContent = "يقوم خبير Gemini الآن بقراءة بيانات الجولة الحية وكتابة النشرة...";
    try {
      const res = await callAI("briefing");
      out.innerHTML = renderMarkdown(res.text);
    } catch (err) {
      out.innerHTML = `<span style="color:#fda4af">${esc(err.message)}</span>`;
    } finally {
      btn.disabled = false;
      btn.textContent = "✨ توليد النشرة الآن";
    }
  });

  // Ask AI Chat (with conversation history & smart player detection chips!)
  const submitQuestion = async (q) => {
    if (!q.trim()) return;
    const log = $("ai-chat-log");
    log.innerHTML += `<div class="chat-bubble user">${esc(q)}</div>`;
    const thinkingId = "thinking-" + Date.now();
    log.innerHTML += `<div id="${thinkingId}" class="chat-bubble bot muted">⏳ جاري البحث في قاعدة بيانات الـ 695 لاعب وتحليل سؤالك...</div>`;
    log.scrollTop = log.scrollHeight;
    $("ai-question-input").value = "";
    try {
      const res = await callAI("ask", q, state.chatHistory);
      state.chatHistory.push({ role: "user", text: q });
      state.chatHistory.push({ role: "bot", text: res.text || "" });
      if (state.chatHistory.length > 8) state.chatHistory = state.chatHistory.slice(-8);

      let matchedHtml = "";
      if (Array.isArray(res.matched_players) && res.matched_players.length) {
        matchedHtml = `<div class="matched-chips-row">
          <span class="muted small">🔍 بطاقة اللاعب:</span>
          ${res.matched_players.map((mp) => `<button class="chip" onclick="openPlayerModal(${mp.id})">${esc(mp.web_name)} (${esc(mp.team_ar)}) • ${mp.rating_10}/10</button>`).join("")}
        </div>`;
      }
      $(thinkingId).classList.remove("muted");
      $(thinkingId).innerHTML = renderMarkdown(res.text) + matchedHtml;
    } catch (err) {
      $(thinkingId).style.color = "#fda4af";
      $(thinkingId).textContent = err.message;
    }
    log.scrollTop = log.scrollHeight;
  };

  $("clear-chat-btn")?.addEventListener("click", () => {
    state.chatHistory = [];
    $("ai-chat-log").innerHTML = `<div class="chat-bubble bot"><div class="ai-rich"><p>تم مسح المحادثة. اكتب اسم أي لاعب أو سؤالك الجديد! ⚽</p></div></div>`;
  });

  $("ai-chat-form").addEventListener("submit", (e) => {
    e.preventDefault();
    submitQuestion($("ai-question-input").value);
  });

  document.querySelectorAll(".prompt-chip").forEach((chip) => {
    chip.addEventListener("click", () => submitQuestion(chip.textContent));
  });
}

// Capture PWA install event as early as possible (before DOMContentLoaded!)
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  state.deferredInstallPrompt = e;
  const btn = $("install-pwa-btn");
  if (btn) {
    btn.classList.remove("hidden");
    btn.classList.add("primary-pill");
  }
});

/* ---------------- PWA Registration ---------------- */
function initPWA() {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }

  const installBtn = $("install-pwa-btn");
  const isStandalone = window.matchMedia("(display-mode: standalone)").matches || window.navigator.standalone === true;
  if (isStandalone && installBtn) {
    installBtn.classList.add("hidden");
    return;
  }

  if (state.deferredInstallPrompt && installBtn) {
    installBtn.classList.add("primary-pill");
  }

  window.addEventListener("appinstalled", () => {
    state.deferredInstallPrompt = null;
    if (installBtn) installBtn.classList.add("hidden");
  });

  if (installBtn) {
    installBtn.addEventListener("click", async () => {
      if (state.deferredInstallPrompt) {
        const promptEv = state.deferredInstallPrompt;
        state.deferredInstallPrompt = null;
        await promptEv.prompt();
        const choice = await promptEv.userChoice;
        if (choice && choice.outcome === "accepted") {
          installBtn.classList.add("hidden");
        }
      } else {
        $("install-modal")?.classList.remove("hidden");
      }
    });
  }
}

/* ---------------- Boot ---------------- */
document.addEventListener("DOMContentLoaded", () => {
  bindNavigation();
  bindEvents();
  initPWA();
  loadAllData(false);

  // Auto-refresh live data every 5 minutes
  state.autoRefreshTimer = setInterval(() => loadAllData(false), 5 * 60 * 1000);
});
