// WoWs 战绩查询 WEBUI 前端逻辑
// 通过 AstrBot Plugin Pages bridge 与后端通信
const bridge = window.AstrBotPluginPage;

// 国家与船只类型中文映射
const NATION_MAP = {
  japan: "日本", usa: "美国", germany: "德国", ussr: "苏联", uk: "英国",
  france: "法国", italy: "意大利", pan_asia: "泛亚", pan_america: "泛美",
  europe: "泛欧", commonwealth: "英联邦", netherlands: "荷兰", spain: "西班牙",
};
const TYPE_MAP = {
  Destroyer: "驱逐舰", Cruiser: "巡洋舰", Battleship: "战列舰",
  AirCarrier: "航空母舰", Submarine: "潜艇", Auxiliary: "辅助船",
};

// 简易状态
const state = {
  ready: false,
  configured: false,
  shipPage: 1,
};

// ==================== 工具函数 ====================

function toast(msg, type = "info") {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.className = `toast ${type}`;
  el.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (el.hidden = true), 3000);
}

function tsToDate(ts) {
  if (!ts) return "-";
  const d = new Date(ts * 1000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function winRate(wins, battles) {
  if (!battles) return "0.0%";
  return ((wins / battles) * 100).toFixed(1) + "%";
}

function avg(val, n) {
  if (!n) return "0";
  return (val / n).toFixed(0);
}

// 统一 API 调用：处理后端可能返回的多种结构
async function apiGet(endpoint, params = {}) {
  try {
    const res = await bridge.apiGet(endpoint, params);
    // Dashboard 通常自动提取 data 字段；兼容原始结构
    if (res && typeof res === "object" && "data" in res && Object.keys(res).length <= 2) {
      return res.data;
    }
    return res;
  } catch (e) {
    const msg = (e && e.message) ? e.message : String(e);
    throw new Error(msg);
  }
}

function el(tag, cls, html) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (html !== undefined) n.innerHTML = html;
  return n;
}

// ==================== 初始化 ====================

async function init() {
  // 等待 bridge 就绪
  try {
    await bridge.ready();
    state.ready = true;
  } catch (e) {
    document.getElementById("status-text").textContent = "Bridge 初始化失败";
    toast("Bridge 初始化失败", "error");
    return;
  }

  // 检查配置状态
  try {
    const status = await apiGet("status");
    state.configured = !!status.configured;
    updateStatusBadge(status);
    if (!state.configured) {
      document.getElementById("config-tip").hidden = false;
    }
  } catch (e) {
    updateStatusBadge({ configured: false, region: "?", language: "?" });
  }

  bindEvents();
}

function updateStatusBadge(status) {
  const badge = document.getElementById("status-badge");
  const text = document.getElementById("status-text");
  if (status.configured) {
    badge.textContent = "已就绪";
    badge.className = "status-badge ok";
    text.textContent = `区服: ${status.region} · 语言: ${status.language}`;
  } else {
    badge.textContent = "未配置";
    badge.className = "status-badge warn";
    text.textContent = "未配置 WG Application ID，查询不可用";
  }
}

// ==================== 事件绑定 ====================

function bindEvents() {
  // 标签切换
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
      document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
      tab.classList.add("active");
      document.getElementById(`panel-${tab.dataset.tab}`).classList.add("active");
    });
  });

  // 玩家查询
  const playerInput = document.getElementById("player-input");
  document.getElementById("player-search-btn").addEventListener("click", searchPlayer);
  playerInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") searchPlayer();
  });

  // 船只百科
  document.getElementById("ship-search-btn").addEventListener("click", () => {
    state.shipPage = 1;
    searchShips();
  });
  document.getElementById("ship-prev").addEventListener("click", () => {
    if (state.shipPage > 1) {
      state.shipPage--;
      searchShips();
    }
  });
  document.getElementById("ship-next").addEventListener("click", () => {
    state.shipPage++;
    searchShips();
  });

  // 公会查询
  const clanInput = document.getElementById("clan-input");
  document.getElementById("clan-search-btn").addEventListener("click", searchClan);
  clanInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") searchClan();
  });
}

function ensureConfigured() {
  if (!state.configured) {
    document.getElementById("config-tip").hidden = false;
    toast("请先配置 WG Application ID", "error");
    return false;
  }
  return true;
}

// ==================== 玩家查询 ====================

async function searchPlayer() {
  if (!ensureConfigured()) return;
  const nickname = document.getElementById("player-input").value.trim();
  if (nickname.length < 3) {
    toast("昵称至少 3 个字符", "warn");
    return;
  }
  const listEl = document.getElementById("player-list");
  const detailEl = document.getElementById("player-detail");
  listEl.innerHTML = '<div class="loading">搜索中…</div>';
  detailEl.innerHTML = "";
  try {
    const data = await apiGet("player/search", { nickname, limit: 20 });
    const players = data.players || [];
    if (!players.length) {
      listEl.innerHTML = '<div class="empty">未找到匹配的玩家</div>';
      return;
    }
    listEl.innerHTML = "";
    players.forEach((p) => {
      const item = el("div", "list-item");
      item.innerHTML = `<div class="item-title">${escapeHtml(p.nickname)}</div>
        <div class="item-sub">ID: ${p.account_id}</div>`;
      item.addEventListener("click", () => loadPlayerDetail(p.account_id, p.nickname));
      listEl.appendChild(item);
    });
    if (players.length === 1) {
      loadPlayerDetail(players[0].account_id, players[0].nickname);
    }
  } catch (e) {
    listEl.innerHTML = `<div class="empty error">查询失败：${escapeHtml(e.message)}</div>`;
  }
}

async function loadPlayerDetail(accountId, nickname) {
  const detailEl = document.getElementById("player-detail");
  detailEl.innerHTML = '<div class="loading">加载详情…</div>';
  try {
    const data = await apiGet("player/info", { account_id: accountId });
    const info = data.player || {};
    renderPlayerDetail(info, nickname);
  } catch (e) {
    detailEl.innerHTML = `<div class="empty error">加载失败：${escapeHtml(e.message)}</div>`;
  }
}

function renderPlayerDetail(info, fallbackNick) {
  const detailEl = document.getElementById("player-detail");
  detailEl.innerHTML = "";
  const nick = info.nickname || fallbackNick || "未知";
  const hidden = info.hidden_profile;

  const header = el("div", "detail-header");
  header.innerHTML = `<h3>${escapeHtml(nick)}</h3>
    <div class="item-sub">ID: ${info.account_id || "-"}</div>`;
  detailEl.appendChild(header);

  if (hidden) {
    detailEl.appendChild(el("div", "empty", "该玩家已隐藏游戏档案"));
    return;
  }

  const stats = info.statistics || {};
  const total = stats.battles || 0;
  const pvp = stats.pvp_solo || {};
  const rank = stats.rank_solo || {};

  const grid = el("div", "stat-grid");
  grid.innerHTML = `
    <div class="stat"><span class="stat-label">总战斗</span><span class="stat-val">${total}</span></div>
    <div class="stat"><span class="stat-label">账号创建</span><span class="stat-val">${tsToDate(info.created_at)}</span></div>
    <div class="stat"><span class="stat-label">最后战斗</span><span class="stat-val">${tsToDate(info.last_battle_time)}</span></div>
  `;
  detailEl.appendChild(grid);

  if (pvp && pvp.battles) {
    detailEl.appendChild(renderModeStats("PVP 单人", pvp));
  }
  if (rank && rank.battles) {
    detailEl.appendChild(renderModeStats("排位 单人", rank));
  }
  if (!pvp.battles && !rank.battles) {
    detailEl.appendChild(el("div", "empty", "暂无 PVP / 排位战绩数据"));
  }
}

function renderModeStats(title, m) {
  const wrap = el("div", "mode-block");
  const battles = m.battles || 0;
  const wins = m.wins || 0;
  const dmg = m.damage_dealt || 0;
  const frags = m.frags || 0;
  wrap.innerHTML = `
    <h4>${title}</h4>
    <div class="stat-grid">
      <div class="stat"><span class="stat-label">场次</span><span class="stat-val">${battles}</span></div>
      <div class="stat"><span class="stat-label">胜率</span><span class="stat-val">${winRate(wins, battles)}</span></div>
      <div class="stat"><span class="stat-label">胜/负</span><span class="stat-val">${wins}/${m.losses || 0}</span></div>
      <div class="stat"><span class="stat-label">场均伤害</span><span class="stat-val">${avg(dmg, battles)}</span></div>
      <div class="stat"><span class="stat-label">总击杀</span><span class="stat-val">${frags}</span></div>
      <div class="stat"><span class="stat-label">场均击杀</span><span class="stat-val">${avg(frags, battles)}</span></div>
      <div class="stat"><span class="stat-label">存活场</span><span class="stat-val">${m.survived_battles || 0}</span></div>
      <div class="stat"><span class="stat-label">最高伤害</span><span class="stat-val">${m.max_damage_dealt || 0}</span></div>
    </div>`;
  return wrap;
}

// ==================== 船只百科 ====================

async function searchShips() {
  if (!ensureConfigured()) return;
  const nation = document.getElementById("ship-nation").value;
  const type = document.getElementById("ship-type").value;
  const keyword = document.getElementById("ship-keyword").value.trim().toLowerCase();
  const listEl = document.getElementById("ship-list");
  const detailEl = document.getElementById("ship-detail");
  listEl.innerHTML = '<div class="loading">查询中…</div>';
  detailEl.innerHTML = "";
  try {
    const data = await apiGet("encyclopedia/ships", {
      nation: nation || undefined,
      type: type || undefined,
      page_no: state.shipPage,
      limit: 100,
    });
    const ships = data.ships || {};
    const meta = data.meta || {};
    const total = meta.total || 0;
    const totalPages = Math.max(1, Math.ceil(total / 100));
    document.getElementById("ship-page-info").textContent = `${state.shipPage} / ${totalPages}`;

    let entries = Object.values(ships);
    if (keyword) {
      entries = entries.filter(
        (s) => (s.name || "").toLowerCase().includes(keyword) || String(s.ship_id).includes(keyword)
      );
    }
    if (!entries.length) {
      listEl.innerHTML = '<div class="empty">未找到匹配的船只</div>';
      return;
    }
    entries.sort((a, b) => (a.tier || 0) - (b.tier || 0));
    listEl.innerHTML = "";
    entries.forEach((s) => {
      const item = el("div", "list-item");
      const premium = s.is_premium ? '<span class="tag gold">金币</span>' : "";
      const special = s.is_special ? '<span class="tag spec">特种</span>' : "";
      item.innerHTML = `
        <div class="item-title">[${romanTier(s.tier)}] ${escapeHtml(s.name)} ${premium}${special}</div>
        <div class="item-sub">${NATION_MAP[s.nation] || s.nation || "?"} · ${TYPE_MAP[s.type] || s.type || "?"}</div>`;
      item.addEventListener("click", () => renderShipDetail(s));
      listEl.appendChild(item);
    });
  } catch (e) {
    listEl.innerHTML = `<div class="empty error">查询失败：${escapeHtml(e.message)}</div>`;
  }
}

function romanTier(t) {
  if (!t) return "?";
  return ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI"][t - 1] || String(t);
}

function renderShipDetail(s) {
  const detailEl = document.getElementById("ship-detail");
  const dp = s.default_profile || {};
  const armour = dp.armour || {};
  const artillery = dp.artillery || {};
  const mobility = dp.mobility || {};
  const conceal = dp.concealment || {};
  const torp = dp.torpedoes || {};

  detailEl.innerHTML = "";
  const header = el("div", "detail-header");
  header.innerHTML = `<h3>[${romanTier(s.tier)}] ${escapeHtml(s.name)}</h3>
    <div class="item-sub">${NATION_MAP[s.nation] || s.nation} · ${TYPE_MAP[s.type] || s.type} · ID: ${s.ship_id}</div>`;
  detailEl.appendChild(header);

  if (s.description) {
    detailEl.appendChild(el("div", "desc", escapeHtml(s.description)));
  }

  const grid = el("div", "stat-grid");
  grid.innerHTML = `
    <div class="stat"><span class="stat-label">血量</span><span class="stat-val">${armour.health || "-"}</span></div>
    <div class="stat"><span class="stat-label">主炮射程</span><span class="stat-val">${(artillery.distance || 0).toFixed(1)} km</span></div>
    <div class="stat"><span class="stat-label">装填时间</span><span class="stat-val">${(artillery.shot_delay || 0).toFixed(1)} s</span></div>
    <div class="stat"><span class="stat-label">最高航速</span><span class="stat-val">${(mobility.max_speed || 0).toFixed(1)} 节</span></div>
    <div class="stat"><span class="stat-label">舵效</span><span class="stat-val">${(mobility.rudder_time || 0).toFixed(1)} s</span></div>
    <div class="stat"><span class="stat-label">水面隐蔽</span><span class="stat-val">${(conceal.detect_distance_by_ship || 0).toFixed(2)} km</span></div>
    <div class="stat"><span class="stat-label">空中隐蔽</span><span class="stat-val">${(conceal.detect_distance_by_plane || 0).toFixed(2)} km</span></div>
    <div class="stat"><span class="stat-label">鱼雷射程</span><span class="stat-val">${torp.distance ? torp.distance.toFixed(1) + " km" : "-"}</span></div>
  `;
  detailEl.appendChild(grid);
}

// ==================== 公会查询 ====================

async function searchClan() {
  if (!ensureConfigured()) return;
  const search = document.getElementById("clan-input").value.trim();
  if (search.length < 2) {
    toast("公会名称至少 2 个字符", "warn");
    return;
  }
  const listEl = document.getElementById("clan-list");
  const detailEl = document.getElementById("clan-detail");
  listEl.innerHTML = '<div class="loading">搜索中…</div>';
  detailEl.innerHTML = "";
  try {
    const data = await apiGet("clan/search", { search, limit: 20 });
    const clans = data.clans || [];
    if (!clans.length) {
      listEl.innerHTML = '<div class="empty">未找到匹配的公会</div>';
      return;
    }
    listEl.innerHTML = "";
    clans.forEach((c) => {
      const item = el("div", "list-item");
      item.innerHTML = `<div class="item-title">[${escapeHtml(c.tag)}] ${escapeHtml(c.name)}</div>
        <div class="item-sub">ID: ${c.clan_id} · 成员: ${c.members_count || "?"}</div>`;
      item.addEventListener("click", () => loadClanDetail(c.clan_id));
      listEl.appendChild(item);
    });
    if (clans.length === 1) {
      loadClanDetail(clans[0].clan_id);
    }
  } catch (e) {
    listEl.innerHTML = `<div class="empty error">查询失败：${escapeHtml(e.message)}</div>`;
  }
}

async function loadClanDetail(clanId) {
  const detailEl = document.getElementById("clan-detail");
  detailEl.innerHTML = '<div class="loading">加载详情…</div>';
  try {
    const data = await apiGet("clan/info", { clan_id: clanId });
    const clan = data.clan || {};
    renderClanDetail(clan);
  } catch (e) {
    detailEl.innerHTML = `<div class="empty error">加载失败：${escapeHtml(e.message)}</div>`;
  }
}

function renderClanDetail(c) {
  const detailEl = document.getElementById("clan-detail");
  detailEl.innerHTML = "";
  const header = el("div", "detail-header");
  header.innerHTML = `<h3>[${escapeHtml(c.tag || "")}] ${escapeHtml(c.name || "")}</h3>
    <div class="item-sub">ID: ${c.clan_id || "-"}</div>`;
  detailEl.appendChild(header);

  if (c.description) {
    detailEl.appendChild(el("div", "desc", escapeHtml(c.description)));
  }

  const grid = el("div", "stat-grid");
  grid.innerHTML = `
    <div class="stat"><span class="stat-label">成员数</span><span class="stat-val">${c.members_count || 0}</span></div>
    <div class="stat"><span class="stat-label">指挥官</span><span class="stat-val">${escapeHtml(c.leader_name || "-")}</span></div>
    <div class="stat"><span class="stat-label">创建者</span><span class="stat-val">${escapeHtml(c.creator_name || "-")}</span></div>
    <div class="stat"><span class="stat-label">创建时间</span><span class="stat-val">${tsToDate(c.created_at)}</span></div>
  `;
  detailEl.appendChild(grid);

  const members = c.members;
  // WG API 返回 members 可能是 dict（键为 account_id）或 list，统一转为数组
  let memberList = [];
  if (Array.isArray(members)) {
    memberList = members;
  } else if (members && typeof members === "object") {
    memberList = Object.values(members);
  }
  if (memberList.length) {
    const block = el("div", "mode-block");
    block.innerHTML = `<h4>成员列表（${memberList.length}）</h4>`;
    const mlist = el("div", "member-list");
    memberList.slice(0, 50).forEach((m) => {
      mlist.appendChild(el("div", "member-item",
        `<span class="m-name">${escapeHtml(m.account_name)}</span><span class="m-role">${escapeHtml(m.role || "")}</span>`));
    });
    block.appendChild(mlist);
    detailEl.appendChild(block);
  }
}

// ==================== 通用 ====================

function escapeHtml(str) {
  if (str == null) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// 启动
init();
