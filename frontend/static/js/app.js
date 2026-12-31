// 月嫂個人檔案維護站 — 前端主程式（vanilla ES module）
"use strict";

// ---------- 小工具 ----------
const $ = (sel, root = document) => root.querySelector(sel);
const el = (tag, props = {}, kids = []) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") n.className = v;
    else if (k === "html") n.innerHTML = v;
    else if (k === "text") n.textContent = v;
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined && v !== false) n.setAttribute(k, v === true ? "" : v);
  }
  for (const c of [].concat(kids)) if (c != null) n.append(c);
  return n;
};
const api = async (path, opts = {}) => {
  const res = await fetch(path, { credentials: "same-origin", headers: { "Content-Type": "application/json" }, ...opts });
  if (res.status === 401) {
    // 未登入：主應用頁導回登入頁；登入頁本身則交給 bootLogin 處理，不跳轉以免迴圈。
    if (!document.getElementById("login-screen")) location.replace("/");
    throw new Error("unauthorized");
  }
  if (!res.ok) {
    let detail = "";
    try { detail = (await res.json()).detail || ""; } catch (e) { /* non-json */ }
    const err = new Error(detail || `${res.status}`);
    err.status = res.status; err.detail = detail;
    throw err;
  }
  return res.status === 204 ? null : res.json();
};
const announce = (msg) => { $("#sr-announcer").textContent = msg; };
let toastTimer;
const toast = (msg, kind = "") => {
  const t = $("#toast"); t.textContent = msg; t.className = "toast" + (kind ? " toast--" + kind : ""); t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => (t.hidden = true), 3200);
  announce(msg);
};

// ---------- 狀態 ----------
const state = { me: null, card: null, quotes: [], roleAmounts: [], history: {}, profile: null, scope: "國內", demand: "月嫂", certDemand: "月嫂", trend: "12m" };
const ROLES = [["月嫂", "月嫂"], ["保母", "托育保母"], ["育嬰師", "育嬰師"], ["幼兒管家", "幼兒管家"]];

// ---------- 登入頁錯誤訊息 ----------
function showLoginError() {
  const err = new URLSearchParams(location.search).get("error");
  if (!err) return;
  const box = $("#login-error"); if (!box) return;
  box.hidden = false;
  const MSG = {
    unbound: "這個 LINE 帳號還沒綁定月嫂資料，請先聯繫客服綁定後再登入。",
    no_d1: "系統尚未設定資料庫連線（請在 backend/.env 填入 Cloudflare 帳號與 D1 Edit API Token）。",
    d1_fail: "連線資料庫失敗，請確認 backend/.env 的 Cloudflare 帳號與 API Token 是否正確。",
    auth: "登入沒有成功，請再試一次。",
  };
  box.textContent = MSG[err] || "登入沒有成功，請再試一次。";
}

// ---------- 頁籤 ----------
const TABS = [["tab-value", "panel-value"]];
function syncSaveBar() {}
function selectTab(tabId = "tab-value", opts = {}) {
  const panel = document.getElementById("panel-value");
  if (!panel) return;
  panel.hidden = false;
  panel.removeAttribute("inert");
  panel.setAttribute("tabindex", "0");
  if (opts.scrollTop !== false) window.scrollTo({ top: 0, behavior: "smooth" });
  requestAnimationFrame(layoutStatusRows);
}
function initTabs() {}

// ---------- A1 健檢卡 ----------
function createHealthHeader() {
  const c = state.card; if (!c) return null;
  const h = c.header;

  // 抬頭：左大頭照與會員標籤，右姓名與電話。有等級的角色各一張小卡，依序往右橫排。右上角是編輯筆。
  const seals = (Array.isArray(h.roles) ? h.roles : []).filter((s) => s.lit);
  const levelClass = (level) => ({
    "皇鑽級": "hc-seal--diamond",
    "金牌級": "hc-seal--gold",
    "專業級": "hc-seal--pro",
    "認證級": "hc-seal--cert",
    "待認證": "hc-seal--pending",
  }[level] || "");
  const sealGrid = seals.length
    ? el("div", { class: "hc-seals", "aria-label": "服務角色" }, seals.map((s) =>
      el("div", {
        class: "hc-seal hc-seal--on " + levelClass(s.level),
        "aria-label": s.level ? `${s.role} ${s.level}` : s.role,
      }, [
        el("span", { class: "hc-seal__medal" }, [
          el("span", { class: "hc-seal__role", text: s.role }),
          s.level ? el("span", { class: "hc-seal__level", text: s.level }) : null,
        ]),
      ])
    ))
    : null;
  const memberBadge = el("span", {
    class: "hc-badge " + (h.member_listed ? "hc-badge--member" : "hc-badge--guest"),
    text: h.member_listed ? "會員" : "非會員",
  });
  const photo = h.photo_url || state.me?.picture_url || "";
  const file = el("input", { type: "file", accept: "image/jpeg,image/png,image/webp,image/gif", class: "visually-hidden" });
  const img = el("img", { class: "hc-avatar__img", alt: "", width: "72", height: "72" });
  const ph = el("span", { class: "hc-avatar__ph", "aria-hidden": "true" });
  if (photo) { img.src = photo; ph.hidden = true; } else img.hidden = true;
  file.addEventListener("change", async () => {
    const picked = file.files && file.files[0];
    if (!picked) return;
    const body = new FormData();
    body.append("file", picked);
    try {
      const res = await fetch("/api/photo", { method: "POST", body, credentials: "same-origin" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "上傳失敗");
      img.src = data.photo_url + "?t=" + Date.now();
      img.hidden = false;
      ph.hidden = true;
      if (state.card?.header) state.card.header.photo_url = data.photo_url;
      toast("照片已更新", "ok");
    } catch (e) {
      toast(e.message || "上傳失敗", "err");
    }
    file.value = "";
  });
  const avatar = el("label", { class: "hc-avatar" }, [
    file,
    img,
    ph,
    el("span", { class: "visually-hidden", text: "上傳大頭照" }),
  ]);
  const editBtn = el("button", {
    type: "button",
    id: "hc-edit-btn",
    class: "hc-edit__btn",
    "aria-label": "編輯角色、大頭貼與會員",
    "aria-haspopup": "menu",
    "aria-expanded": "false",
    commandfor: "hc-edit-menu",
    command: "toggle-popover",
  });
  editBtn.innerHTML = '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true" focusable="false"><path fill="currentColor" d="M4 17.2V20h2.8l8.3-8.3-2.8-2.8L4 17.2zm14.7-9.1a.75.75 0 0 0 0-1.1l-1.7-1.7a.75.75 0 0 0-1.1 0l-1.3 1.3 2.8 2.8 1.3-1.3z"/></svg>';
  const editMenu = el("div", { id: "hc-edit-menu", class: "hc-menu", popover: "auto" }, [
    el("div", { focusgroup: "menu nomemory", "aria-labelledby": "hc-edit-btn" }, [
      el("button", { type: "button" }, [
        el("span", {
          class: "hc-menu__icon",
          html: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"><path fill="currentColor" d="M12 12a4 4 0 1 0-4-4 4 4 0 0 0 4 4zm0 2c-3.33 0-8 1.67-8 5v1h16v-1c0-3.33-4.67-5-8-5z"/></svg>',
        }),
        el("span", { text: "角色" }),
      ]),
      el("button", { type: "button" }, [
        el("span", {
          class: "hc-menu__icon",
          html: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"><path fill="currentColor" d="M9 4 7.2 6H4a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-3.2L15 4H9zm3 13a4 4 0 1 1 0-8 4 4 0 0 1 0 8z"/></svg>',
        }),
        el("span", { text: "更新大頭貼" }),
      ]),
      el("button", { type: "button" }, [
        el("span", {
          class: "hc-menu__icon",
          html: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"><path fill="currentColor" d="M20 4H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2zm0 14H4V8h16zm-9-7H6v2h5zm7 4H6v2h12z"/></svg>',
        }),
        el("span", { text: "加入會員" }),
      ]),
    ]),
  ]);
  const editWrap = el("div", { class: "hc-edit" }, [editBtn, editMenu]);
  const header = el("header", { class: "hc-header" }, [
    el("div", { class: "hc-header__identity" }, [avatar, memberBadge]),
    el("div", { class: "hc-header__body" }, [
      el("hgroup", {}, [
        el("div", { class: "hc-header__title" }, [
          el("span", { text: `親愛的 ${h.name}` }),
          h.phone_masked ? el("span", { class: "hc-header__phone", text: h.phone_masked }) : null,
        ]),
        el("p", { class: "hc-header__sub", text: "您的個人專業檔案健檢卡" }),
      ]),
      sealGrid,
    ]),
    editWrap,
  ]);
  bindHeaderMenu(editBtn, editMenu);
  return header;
}
function renderCard() {
  const root = $("#card-root"); if (!root) return; root.replaceChildren();
  const c = state.card; if (!c) return;

  // 完整度 + 專業進度（並排）
  const cm = c.completeness;
  const okDeg = Math.round(cm.complete / cm.total * 360);
  const warnDeg = Math.round(cm.to_fix / cm.total * 360);
  const donut = el("div", { class: "donut" }, [
    el("div", { class: "donut__label" }, [
      el("div", { class: "donut__pct", text: cm.percent + "%" }),
      el("div", { class: "donut__cap", text: "已完成" }),
    ]),
  ]);
  donut.style.setProperty("--ok-deg", okDeg + "deg");
  donut.style.setProperty("--warn-deg", warnDeg + "deg");

  const completenessCard = el("div", { class: "card" }, [
    el("h2", { text: "我的檔案完整度" }),
    el("div", { class: "donut-row" }, [
      donut,
      el("div", { class: "legend" }, [
        legendRow("ok", "完整", cm.complete),
        legendRow("warn", "要補", cm.to_fix),
        legendRow("miss", "缺少", cm.missing),
        el("div", { class: "donut__cap", text: `共 ${cm.total} 項` }),
      ]),
    ]),
    el("div", { class: "hc-hint" + (cm.to_fix + cm.missing === 0 ? " hc-hint--ok" : ""), text: cm.hint }),
    cm.footnote ? el("p", { class: "hc-footnote", text: cm.footnote }) : null,
  ]);

  const pr = c.progress;
  const pips = el("span", { class: "pips" }, Array.from({ length: pr.competency_total }, (_, i) =>
    el("span", { class: "pip" + (i < pr.competency_have ? " pip--on" : "") })));
  const progressCard = el("div", { class: "card" }, [
    el("h2", { text: "我的專業進度" }),
    el("div", { class: "prog" }, [
      el("div", { class: "prog__row" }, [el("span", { class: "prog__label", text: "必備職能" }), pips,
        el("span", { class: "legend__n", text: `${pr.competency_have} / ${pr.competency_total} 類` })]),
      el("div", { class: "prog__row" }, [el("span", { class: "prog__label", text: "客戶問卷" }),
        el("span", { class: pr.survey_done ? "prog__ok" : "", text: pr.survey_label })]),
      el("div", { class: "prog__row" }, [el("span", { class: "prog__label", text: "人格問卷" }),
        el("span", { class: pr.personality_done ? "prog__ok" : "prog__pending", text: pr.personality_label })]),
      el("div", { class: "prog__row" }, [el("span", { class: "prog__label", text: "檔期狀態" }),
        el("span", { text: "● " + pr.schedule_status })]),
    ]),
  ]);
  root.append(el("div", { class: "hc-two" }, [completenessCard, progressCard]));

  // 5類職能 + 加分項目
  root.append(el("div", { class: "card" }, [
    el("h2", { text: "月嫂必備 5 類職能" }),
    el("div", { class: "comp-grid" }, c.competencies.map((x) =>
      el("div", { class: "comp " + (x.status === "完整" ? "comp--ok" : "comp--miss") }, [
        el("div", { class: "comp__icon", text: x.icon || (x.status === "完整" ? "✅" : "➕") }),
        el("div", { class: "comp__name", text: x.name }),
        el("div", { class: "comp__tag", text: x.label || (x.status === "完整" ? "✓已有" : "!待補") }),
        el("div", { class: "comp__action", text: x.action || "" }),
      ])
    )),
    (c.bonus_items && c.bonus_items.length)
      ? el("p", { class: "hc-bonus", text: `★ 另有加分項目：${c.bonus_items.join("、")} 等 ${c.bonus_items.length + 1} 項` })
      : null,
  ]));

  // 檔期
  const s = c.schedule;
  root.append(el("div", { class: "card" }, [
    el("h2", { text: "未來 90 天可接案檔期" }),
    el("div", { class: "sched-legend" }, [
      el("span", {}, [el("span", { class: "dot dot--ok" }), "可接案"]),
      el("span", {}, [el("span", { class: "dot", style: "background:var(--booked)" }), "已接案"]),
    ]),
    el("div", { class: "sched-bar" }),
    el("div", { class: "sched-stats" }, [
      stat(s.available_90, "未來 90 天可接"),
      stat(s.available_180, "未來 180 天可接"),
      stat(s.available_365, "未來 365 天可接"),
    ]),
    el("div", { class: "hc-hint" + (s.available_90 > 0 ? " hc-hint--ok" : ""), text: s.hint }),
  ]));
}
function legendRow(k, label, n) {
  return el("div", { class: "legend__row" }, [
    el("span", { class: "dot dot--" + k }), el("span", { text: label }), el("span", { class: "legend__n", text: n }),
  ]);
}
function stat(n, cap) {
  return el("div", { class: "stat" }, [el("div", { class: "stat__n", text: n + " 天" }), el("div", { class: "stat__cap", text: cap })]);
}

// ---------- A2 個人加值 ----------
function quoteFor(demand, scope) { return state.quotes.find((q) => q.demand === demand && q.scope === scope); }
function roleAmountScopeKey(scope) { return scope === "海外" ? "國外" : "國內"; }
function roleCardAmount(kind) {
  const row = (state.roleAmounts || []).find((item) => item.角色 === state.demand);
  if (!row) return 0;
  const key = `${kind}_${roleAmountScopeKey(state.scope)}金額`;
  return Number(row[key]) || 0;
}
function roleTotalAmount() {
  const row = (state.roleAmounts || []).find((item) => item.角色 === state.demand);
  if (!row) return 0;
  const key = `角色總報價_${roleAmountScopeKey(state.scope)}金額`;
  return Number(row[key]) || 0;
}
function applyRoleAmounts(payload) {
  if (payload && Array.isArray(payload.role_amounts)) state.roleAmounts = payload.role_amounts;
}
function fieldText(name) { return String(state.profile?.fields?.[name] || "").trim(); }
function toDateInput(value) {
  const text = String(value || "").trim().replace(/[./]/g, "-");
  const m = text.match(/^(\d{4})-(\d{1,2})-(\d{1,2})/);
  if (!m) return "";
  return `${m[1]}-${m[2].padStart(2, "0")}-${m[3].padStart(2, "0")}`;
}
function fromDateInput(value) {
  const text = String(value || "").trim();
  const m = text.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  return m ? `${m[1]}/${m[2]}/${m[3]}` : text;
}
function monthLabel(ym) {
  const [y, m] = String(ym || "").split("-");
  return y && m ? `${y}年${Number(m)}月` : ym;
}
function historyFor(scope) {
  const bag = state.history || {};
  const byRole = bag[state.demand];
  if (byRole && !Array.isArray(byRole) && (byRole["國內"] || byRole["海外"])) {
    const rows = byRole[scope] || [];
    return Array.isArray(rows) ? rows : [];
  }
  const rows = bag[scope] || [];
  return Array.isArray(rows) ? rows : [];
}
function roleLabel(demand) {
  return (ROLES.find(([, value]) => value === demand) || [demand])[0];
}
function certItems() {
  return Array.isArray(state.profile?.certs) ? state.profile.certs : [];
}
function certSummary(text) {
  const uploaded = certItems().map((item) => item["主名稱與級別"] || item["主名稱"]).filter(Boolean);
  if (uploaded.length) {
    const shown = uploaded.slice(0, 3).join("、");
    return uploaded.length > 3 ? `${shown} 等 ${uploaded.length} 項` : shown;
  }
  const names = [];
  for (const line of String(text || "").split(/\n/)) {
    const parts = line.split("｜");
    if (parts.length >= 2 && parts[1].trim()) names.push(parts[1].trim());
  }
  if (names.length) {
    const shown = names.slice(0, 3).join("、");
    return names.length > 3 ? `${shown} 等 ${names.length} 項` : shown;
  }
  return String(text || "").trim();
}
function certFieldList(item) {
  const rows = [
    ["發證單位", item["發證單位"]],
    ["主名稱與級別", item["主名稱與級別"] || [item["主名稱"], item["級別"]].filter(Boolean).join(" ")],
    ["專業領域", item["專業領域"]],
    ["發證日期", item["發證日期"]],
  ];
  return el("dl", { class: "cert-fields" }, rows.flatMap(([label, value]) => [
    el("dt", { text: label }),
    el("dd", { text: value || "未讀出" }),
  ]));
}
async function refreshAfterCertChange(payload) {
  if (payload?.healthcard) state.card = payload.healthcard;
  if (payload?.quote) state.quotes = payload.quote;
  applyRoleAmounts(payload);
  if (payload?.history) state.history = payload.history;
  if (payload?.certs && state.profile) state.profile.certs = payload.certs;
  if (payload?.notices) state.profile = { ...(state.profile || {}), notices: payload.notices, notice_unread: payload.notice_unread };
  const profile = await api("/api/profile").catch(() => null);
  if (profile) state.profile = profile;
  renderCard(); renderValue(); renderEdit(); renderNoticeBell();
}
function certBoardRows() {
  return Array.isArray(state.profile?.cert_board) ? state.profile.cert_board : [];
}
function certsInCategory(categoryId) {
  return certItems()
    .filter((item) => (item["類別"] || "unsorted") === categoryId)
    .sort((a, b) => String(a["發證日期"] || "").localeCompare(String(b["發證日期"] || ""), "zh-Hant"));
}
function certMissingLabel(value, fieldName) {
  const text = String(value || "").trim();
  if (!text || text === "未載明" || text === "未讀出") return `【${fieldName}未載明】`;
  return text;
}
function startYearMoneyNode() {
  return cardAmountNode(roleCardAmount("年資"));
}
function tierLineNode(text, deduct = false) {
  return el("p", { class: deduct ? "oncases-tier__deduct" : "", text });
}
function oncasesNoteLine(text) {
  return el("p", { class: "oncases-tier__deduct oncases-tier__note", text });
}
const ROLE_CERT_PASS_COUNT = {
  月嫂: 3,
  托育保母: 2,
  育嬰師: 3,
  幼兒管家: 2,
};
function certThresholdLine(role = state.demand) {
  const n = ROLE_CERT_PASS_COUNT[role];
  if (!n) return null;
  return tierLineNode(`低於${n}張扣分`, true);
}
function startYearTierNode() {
  const overseas = state.scope === "海外";
  const bonus = overseas
    ? [
        `達到4年+${scopeTierAmount(100, 100)}元`,
        `達到6年+${scopeTierAmount(250, 250)}元`,
        `達到8年+${scopeTierAmount(400, 400)}元`,
      ]
    : [
        `達到3年+${scopeTierAmount(100, 100)}元`,
        `達到5年+${scopeTierAmount(200, 200)}元`,
        `達到7年+${scopeTierAmount(300, 300)}元`,
      ];
  const deduct = overseas
    ? [
        `未滿1年${scopeTierAmount(-300, -300)}元`,
        `滿1年未滿2年${scopeTierAmount(-200, -200)}元`,
        `滿2年未滿3年${scopeTierAmount(-100, -100)}元`,
      ]
    : [
        `未滿1年${scopeTierAmount(-200, -200)}元`,
        `滿1年未滿2年${scopeTierAmount(-100, -100)}元`,
      ];
  return el("div", { class: "oncases-tier" }, [
    ...bonus.map((text) => tierLineNode(text)),
    ...deduct.map((text) => tierLineNode(text, true)),
  ]);
}
function certCountAmount() {
  const row = (state.roleAmounts || []).find((item) => item.角色 === state.certDemand);
  return Number(row?.["證書張數加分金額"]) || 0;
}
function certCountTierNode() {
  const overseas = state.scope === "海外";
  const deduct = overseas
    ? [
        "缺一類-200元",
        "缺兩類-300元",
        "缺三類-300元",
        "若有專業證照，缺一類0元",
        "若有專業證照，缺兩類扣300元",
        "若有專業證照，缺三類扣300元",
      ]
    : [
        "缺一類-100元",
        "缺兩類-200元",
        "缺三類-200元",
        "若有專業證照，缺一類0元",
        "若有專業證照，缺兩類扣100元",
        "若有專業證照，缺三類扣200元",
      ];
  return el("div", { class: "oncases-tier" }, [
    tierLineNode(`達到5張+${scopeTierAmount(50, 50)}元`),
    tierLineNode(`達到8張+${scopeTierAmount(100, 100)}元`),
    certThresholdLine(state.certDemand),
    ...deduct.map((text) => tierLineNode(text, true)),
  ]);
}
function cardAmountNode(money) {
  const n = Number(money) || 0;
  const moneyClass = "start-year-amount" + (n < 0 ? " is-minus" : (n > 0 ? " is-plus" : ""));
  return el("p", { class: moneyClass }, [
    el("span", { class: "start-year-amount__num", text: `${n > 0 ? "+" : ""}${n}` }),
    el("span", { class: "start-year-amount__unit", text: "元/日" }),
  ]);
}
function certLineNode(item) {
  const title = item["主名稱與級別"] || item["主名稱"] || "證書";
  const issuer = certMissingLabel(item["發證單位"], "發證單位");
  const issued = certMissingLabel(item["發證日期"], "發證日期");
  const bothMissing = issuer.startsWith("【") && issued.startsWith("【");
  const body = el("div", { class: "cert-line__body" }, [
    el("p", { class: "cert-line__top" }, [
      el("span", { text: title }),
    ]),
    ...(bothMissing
      ? [
          el("p", { class: "cert-line__bot" }, [el("span", { text: issuer })]),
          el("p", { class: "cert-line__bot" }, [el("span", { text: issued })]),
        ]
      : [
          el("p", { class: "cert-line__bot" }, [
            el("span", { text: issuer }),
            el("span", { text: issued }),
          ]),
        ]),
  ]);
  const wrap = el("div", { class: "cert-line" }, [
    el("img", {
      class: "cert-line__icon",
      src: "/static/ICON/certificate.png",
      alt: "",
      width: "28",
      height: "28",
      "aria-hidden": "true",
    }),
    body,
  ]);
  if (item["申請中"]) {
    body.append(el("p", { class: "cert-line__wait", text: "已提出申請" }));
  } else if (item.id) {
    const btn = el("button", { type: "button", class: "cert-appeal", text: "提出申請" });
    btn.setAttribute("aria-label", `提出申請：${title}`);
    btn.addEventListener("click", () => openCertAppeal(item));
    body.append(btn);
  }
  return wrap;
}
function certListNode(categoryId, role) {
  const items = certsInCategory(categoryId);
  const box = el("div", { class: "cert-group" });
  if (!items.length) {
    const row = certBoardRows().find((item) => item.id === categoryId);
    const need = row?.roles?.[role] === "必備";
    box.append(el("div", { class: "cert-empty-row" }, [
      el("p", { class: "cert-empty" + (need ? " cert-empty--need" : ""), text: need ? "還缺" : "還沒有" }),
    ]));
    return box;
  }
  items.forEach((item) => box.append(certLineNode(item)));
  return box;
}
function roleMarkNode(mark) {
  const text = mark || "—";
  const kind = text === "必備" ? "need" : (text === "加分標記" ? "plus" : (text === "不易扣分" ? "soft" : "none"));
  return el("span", { class: "cert-mark cert-mark--" + kind, text });
}
function roleMissingCount(demand) {
  return certBoardRows().filter((row) => (
    row.id !== "unsorted"
    && row.roles?.[demand] === "必備"
    && !certsInCategory(row.id).length
  )).length;
}
function certRoleSwitch(idPrefix, onPick) {
  const name = idPrefix + "role";
  const legendId = name + "-legend";
  const group = el("div", {
    class: "scope-switch value-pick--roles cert-role-switch",
    role: "radiogroup",
    "aria-labelledby": legendId,
  });
  ROLES.forEach(([text, value]) => {
    const miss = roleMissingCount(value);
    const input = el("input", { type: "radio", name, value });
    if (value === state.certDemand) input.checked = true;
    input.addEventListener("change", () => { if (input.checked) onPick(value); });
    const label = el("label", {}, [
      input,
      el("span", { text }),
      el("span", {
        class: "cert-role-dot" + (miss ? " cert-role-dot--miss" : " cert-role-dot--ok"),
        text: miss ? String(miss) : "",
        "aria-hidden": "true",
      }),
    ]);
    label.setAttribute("aria-label", miss ? `${text}，還缺 ${miss} 項` : `${text}，沒有缺項`);
    group.append(label);
  });
  return el("fieldset", { class: "value-pick value-pick--roles" }, [
    el("legend", { id: legendId, text: "角色" }),
    group,
  ]);
}
function certBoard(idPrefix = "cert_") {
  const wrap = el("div", { class: "cert-board" });
  wrap.append(certRoleSwitch(idPrefix, (value) => {
    state.certDemand = value;
    renderValue();
    renderEdit();
    if ($("#field-dialog")?.open && fieldDialogState.field === "相關證照名稱") {
      $("#field-dialog-body").replaceChildren(certBoard("d_cert_"));
    }
  }));
  const table = el("table", { class: "cert-table" });
  const head = el("tr", {}, [
    el("th", { class: "cert-col-level", scope: "col" }, [
      el("span", { class: "cert-level-tag", text: "層級" }),
    ]),
    el("th", { class: "cert-col-name", scope: "col", text: "類別" }),
    el("th", { class: "cert-col-certs", scope: "col", text: "已上傳證書" }),
    ...ROLES.map(([, demand]) => el("th", {
      class: "cert-col-role" + (demand === state.certDemand ? " is-current" : ""),
      scope: "col",
      text: roleLabel(demand),
    })),
  ]);
  table.append(el("thead", {}, [head]));
  const body = el("tbody");
  certBoardRows().forEach((row) => {
    if (row.id === "unsorted" && !certsInCategory("unsorted").length) return;
    const levelKey = row.level === "共通門檻" ? "gate" : (row.level === "能力職能" ? "skill" : (row.level === "隱性加分" ? "bonus" : "other"));
    const nameLine = el("span", { class: "cert-name-row" }, [
      el("span", { class: "cert-name", text: row.name }),
    ]);
    const recognized = String(row.recognized || "").trim();
    if (recognized) {
      const info = el("button", { type: "button", class: "cert-info" }, [
        el("img", { src: "/static/ICON/info.png", alt: "", width: "22", height: "22", "aria-hidden": "true" }),
      ]);
      info.setAttribute("aria-label", `${row.name}說明`);
      info.addEventListener("click", () => openCertInfo(row.name, recognized));
      nameLine.append(info);
    }
    const nameCell = el("th", { class: "cert-col-name", scope: "row" }, [
      el("span", { class: "cert-level-inline", "data-level": levelKey, text: row.level }),
      nameLine,
    ]);
    body.append(el("tr", { "data-level": levelKey }, [
      el("td", { class: "cert-col-level" }, [
        el("span", { class: "cert-level-tag", "data-level": levelKey, text: row.level }),
      ]),
      nameCell,
      el("td", { class: "cert-col-certs" }, [certListNode(row.id, state.certDemand)]),
      ...ROLES.map(([, demand]) => el("td", {
        class: "cert-col-role" + (demand === state.certDemand ? " is-current" : ""),
      }, [roleMarkNode(row.roles?.[demand])])),
    ]));
  });
  table.append(body);
  wrap.append(el("div", {
    class: "cert-table-wrap",
    tabindex: "0",
    role: "region",
    "aria-label": "證書對照",
  }, [table]));

  const fileId = idPrefix + "file";
  const progressId = idPrefix + "progress";
  const pick = el("label", { class: "cert-upload", for: fileId }, ["上傳證書"]);
  const file = el("input", {
    id: fileId, name: "cert_photo", type: "file",
    accept: "image/jpeg,image/png,image/webp,image/gif,application/pdf",
    multiple: true, class: "cert-file",
  });
  const progress = el("progress", { id: progressId, class: "cert-progress" });
  const progressLabel = el("label", { for: progressId, class: "cert-progress-label", text: "正在讀證書" });
  const progressBox = el("div", { class: "cert-progress-box", hidden: true }, [progressLabel, progress]);
  wrap.append(el("div", { class: "cert-upload-bar" }, [pick, file, progressBox]));

  file.addEventListener("change", async () => {
    const picked = [...(file.files || [])];
    file.value = "";
    if (!picked.length) return;
    progressBox.hidden = false;
    file.disabled = true;
    try {
      for (const photo of picked) {
        const body = new FormData();
        body.append("file", photo);
        const res = await fetch("/api/certs", { method: "POST", body, credentials: "same-origin" });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || "上傳失敗");
        await refreshAfterCertChange(data);
      }
      toast("證書已上傳", "ok");
      if ($("#field-dialog")?.open && fieldDialogState.field === "相關證照名稱") {
        $("#field-dialog-body").replaceChildren(certBoard("d_cert_"));
      }
    } catch (e) {
      toast(e.message || e.detail || "上傳失敗", "err");
    } finally {
      progressBox.hidden = true;
      file.disabled = false;
    }
  });
  return wrap;
}
function certUploadPanel(idPrefix = "cert_") {
  return certBoard(idPrefix);
}
function certCard(options = {}) {
  const showValue = !!options.showValue;
  const title = el("h2", { text: "證書" });
  return el("section", { class: "cert-board-shell" }, [
    el("article", { class: "card cert-board-card" + (showValue ? " cert-board-card--value" : "") }, showValue
      ? [
          el("div", { class: "cert-board-head" }, [
            title,
            cardAmountNode(certCountAmount()),
          ]),
          certCountTierNode(),
          certBoard("f_cert_"),
        ]
      : [
          title,
          certBoard("f_cert_"),
        ]),
  ]);
}
function openCertInfo(title, text) {
  const dialog = $("#cert-info-dialog");
  const heading = $("#cert-info-title");
  const body = $("#cert-info-text");
  if (!dialog || !heading || !body) return;
  heading.textContent = title || "說明";
  body.textContent = text || "";
  if (!dialog.open) dialog.showModal();
}
function initCertInfoDialog() {
  const dialog = $("#cert-info-dialog");
  if (!dialog) return;
  dialog.addEventListener("close", () => { dialog.returnValue = ""; });
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    const outside = (e) => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    let pressedOutside = false;
    dialog.addEventListener("pointerdown", (e) => { pressedOutside = outside(e); });
    dialog.addEventListener("pointerup", (e) => {
      if (pressedOutside && outside(e)) dialog.close();
    });
  }
}
let certAppealTarget = null;
function openCertAppeal(item) {
  certAppealTarget = item;
  const dialog = $("#cert-appeal-dialog");
  if (dialog && !dialog.open) dialog.showModal();
}
function initCertAppealDialog() {
  const dialog = $("#cert-appeal-dialog");
  if (!dialog) return;
  dialog.addEventListener("close", async () => {
    const ok = dialog.returnValue === "ok";
    dialog.returnValue = "";
    const item = certAppealTarget;
    certAppealTarget = null;
    if (!ok || !item?.id) return;
    try {
      const data = await api("/api/certs/" + encodeURIComponent(item.id) + "/appeal", { method: "POST" });
      await refreshAfterCertChange(data);
      toast("已提出申請", "ok");
    } catch (e) {
      toast(e.detail || "申請沒送出", "err");
    }
  });
}
function renderNoticeBell() {
  const count = Number(state.profile?.notice_unread || 0);
  const badge = $("#notice-count");
  const bell = $("#notice-bell");
  if (badge) {
    badge.hidden = count < 1;
    badge.textContent = count > 9 ? "9+" : String(count);
  }
  if (bell) bell.setAttribute("aria-label", count ? `通知，有 ${count} 則新訊息` : "通知");
}
function renderNoticeList() {
  const list = $("#notice-list");
  if (!list) return;
  const items = Array.isArray(state.profile?.notices) ? state.profile.notices : [];
  list.replaceChildren();
  if (!items.length) {
    list.append(el("p", { class: "cert-empty", text: "目前沒有通知" }));
    return;
  }
  items.forEach((item) => {
    list.append(el("article", { class: "notice-item" + (item.read ? "" : " notice-item--new") }, [
      el("p", { class: "notice-item__title", text: item.title || "通知" }),
      el("p", { class: "notice-item__body", text: item.body || "" }),
    ]));
  });
}
function initNoticeBell() {
  const bell = $("#notice-bell");
  const dialog = $("#notice-dialog");
  if (!bell || !dialog) return;
  bell.addEventListener("click", async () => {
    try {
      const data = await api("/api/notices");
      if (state.profile) {
        state.profile.notices = data.notices || [];
        state.profile.notice_unread = data.notice_unread || 0;
      }
    } catch (e) { /* 仍打開現有通知 */ }
    renderNoticeList();
    if (!dialog.open) dialog.showModal();
    try {
      const read = await api("/api/notices/read", { method: "POST" });
      if (state.profile) {
        state.profile.notices = read.notices || [];
        state.profile.notice_unread = 0;
      }
      renderNoticeBell();
    } catch (e) { /* 已讀失敗不擋查看 */ }
  });
}
const startYearState = {
  recognized: false, year: "", savedYear: "", uploaded: false,
  fileName: "", fileUrl: "", mime: "", note: "",
};
function dbStartYear() {
  return String(state.profile?.fields?.["服務起始年"] || "").trim();
}
function keepSavedStartYear() {
  startYearState.savedYear = startYearState.savedYear || dbStartYear();
  startYearState.year = startYearState.savedYear;
  startYearState.note = "";
}
function syncStartYearSave() {
  const save = $("#field-dialog-save");
  if (!save || fieldDialogState.field !== "服務起始年" || fieldDialogState.askingLeave) return;
  save.disabled = !startYearState.recognized;
}
function startYearNotice(detail) {
  const text = String(detail || "");
  if (/圖片|pdf|PDF/.test(text)) return "請改傳圖片或 PDF";
  return "上傳沒成功，請再傳一次";
}
function pickedContractName(file) {
  return String(file?.name || "").trim();
}
function contractFileName(contract, fallback = "") {
  return String(fallback || contract?.original_name || "").trim();
}
function isContractImage(mime, name) {
  return /^image\//.test(String(mime || "")) || /\.(jpe?g|png|webp|gif)$/i.test(String(name || ""));
}
function fillStartYearFromContract(contract, { applyRecognizedYear = false } = {}) {
  const year = String(contract?.start_year || "").trim();
  startYearState.uploaded = Boolean(contract?.filename || contract?.file_url);
  startYearState.fileName = contractFileName(contract);
  startYearState.fileUrl = String(contract?.file_url || "");
  startYearState.mime = String(contract?.mime || "");
  startYearState.note = "";
  if (applyRecognizedYear && contract?.status === "recognized" && year) {
    startYearState.recognized = true;
    startYearState.year = year;
    return;
  }
  startYearState.recognized = Boolean(contract?.status === "recognized" && year);
  keepSavedStartYear();
  if (!startYearState.uploaded) {
    startYearState.fileName = "";
    startYearState.fileUrl = "";
    startYearState.mime = "";
  }
}
function bindContractRipple(node) {
  if (!node) return;
  node.classList.add("contract-ripple-host");
  node.addEventListener("pointerdown", (ev) => {
    const rect = node.getBoundingClientRect();
    const size = Math.max(rect.width, rect.height);
    const ink = el("span", { class: "contract-ripple" });
    ink.style.inlineSize = ink.style.blockSize = size + "px";
    ink.style.left = (ev.clientX - rect.left - size / 2) + "px";
    ink.style.top = (ev.clientY - rect.top - size / 2) + "px";
    node.append(ink);
    ink.addEventListener("animationend", () => ink.remove());
  });
}
let pendingContractFileInput = null;
function hasUploadedContract() {
  return Boolean(startYearState.uploaded && (startYearState.fileName || startYearState.fileUrl));
}
function openContractFilePicker(fileInput) {
  if (!fileInput || fileInput.disabled) return;
  fileInput.click();
}
function requestContractPick(fileInput) {
  if (!hasUploadedContract()) {
    openContractFilePicker(fileInput);
    return;
  }
  const dialog = $("#contract-replace-dialog");
  if (!dialog) {
    openContractFilePicker(fileInput);
    return;
  }
  pendingContractFileInput = fileInput;
  dialog.returnValue = "";
  dialog.showModal();
}
function initContractReplaceDialog() {
  const dialog = $("#contract-replace-dialog");
  const ok = $("#contract-replace-ok");
  ok?.addEventListener("click", () => {
    openContractFilePicker(pendingContractFileInput);
  });
  dialog?.addEventListener("close", () => {
    pendingContractFileInput = null;
    if (dialog) dialog.returnValue = "";
  });
}
function startYearPanel(idPrefix = "d_") {
  const wrap = el("div", { class: "contract-panel" });
  const fileId = idPrefix + "contract_file";
  const yearId = idPrefix + "服務起始年";
  const progressId = idPrefix + "contract_progress";
  const currentYear = dbStartYear();
  const hintId = idPrefix + "contract_hint";
  const existing = state.profile?.service_contract;
  startYearState.savedYear = currentYear;
  startYearState.year = currentYear;
  startYearState.note = "";
  if (existing?.filename) fillStartYearFromContract(existing);
  else {
    startYearState.recognized = false;
    startYearState.uploaded = false;
    startYearState.fileName = "";
    startYearState.fileUrl = "";
    startYearState.mime = "";
  }

  const uploadSection = el("section", { class: "contract-section" });
  uploadSection.append(
    el("h2", { class: "contract-section-title", text: "服務合約" }),
    el("p", { class: "contract-lead", id: hintId, text: "請上傳服務合約。圖片或 PDF 都可以。" }),
  );
  const uploadCard = el("article", { class: "contract-card contract-upload-card" });
  const pick = el("button", { type: "button", class: "contract-row contract-upload" }, [
    el("span", { class: "contract-row-icon", "aria-hidden": "true", text: "＋" }),
    el("span", { class: "contract-row-copy" }, [
      el("span", { class: "contract-setting-label", text: "上傳合約" }),
      el("span", { class: "contract-row-sub", text: "圖片或 PDF" }),
    ]),
    el("span", { class: "contract-setting-value", text: "選擇檔案" }),
  ]);
  const file = el("input", {
    id: fileId, name: "service_contract", type: "file",
    accept: "image/jpeg,image/png,image/webp,image/gif,application/pdf",
    class: "cert-file", "aria-describedby": hintId,
  });
  const progress = el("progress", { id: progressId, class: "cert-progress" });
  const progressLabel = el("label", { for: progressId, class: "hint", text: "讀取中" });
  const progressBox = el("div", { class: "cert-progress-box", hidden: true }, [progressLabel, progress]);
  const fileRow = el("div", { class: "contract-row contract-file-row", hidden: true });
  const thumb = el("img", { class: "contract-thumb", alt: "", hidden: true });
  const fileIcon = el("span", { class: "contract-file-icon", text: "PDF", hidden: true, "aria-hidden": "true" });
  const fileCopy = el("span", { class: "contract-row-copy" });
  const fileName = el("p", { class: "contract-file-name" });
  const fileSub = el("p", { class: "contract-row-sub", text: "已上傳的合約" });
  fileCopy.append(fileName, fileSub);
  const again = el("button", { type: "button", class: "contract-again", text: "重新上傳" });
  fileRow.append(thumb, fileIcon, fileCopy, again);
  uploadCard.append(pick, file, progressBox, fileRow);
  uploadSection.append(uploadCard);

  const yearSection = el("section", { class: "contract-section" });
  yearSection.append(el("h2", { class: "contract-section-title", text: "目前年份" }));
  const yearCard = el("article", { class: "contract-card contract-year-card" });
  const yearNote = el("p", { class: "contract-year-note", hidden: true });
  const yearInput = el("input", {
    id: yearId, name: "服務起始年", type: "text", inputmode: "numeric",
    autocomplete: "off", autocorrect: "off", autocapitalize: "none", spellcheck: "false",
    value: startYearState.year || currentYear,
    readonly: true, "aria-readonly": "true",
  });
  yearCard.append(
    el("div", { class: "contract-row contract-setting" }, [
      el("span", { class: "contract-row-icon", "aria-hidden": "true", text: "年" }),
      el("label", { for: yearId, class: "contract-setting-label", text: "開始服務年份" }),
      yearInput,
    ]),
    yearNote,
  );
  yearSection.append(yearCard);
  wrap.append(uploadSection, yearSection);
  bindContractRipple(pick);
  bindContractRipple(again);
  pick.addEventListener("click", () => requestContractPick(file));
  again.addEventListener("click", () => requestContractPick(file));

  const paint = () => {
    const hasFile = Boolean(startYearState.uploaded && (startYearState.fileName || startYearState.fileUrl));
    pick.hidden = hasFile;
    fileRow.hidden = !hasFile;
    fileName.textContent = startYearState.fileName || "已上傳的合約";
    fileSub.textContent = isContractImage(startYearState.mime, startYearState.fileName) ? "圖片合約" : "PDF 合約";
    const image = isContractImage(startYearState.mime, startYearState.fileName);
    thumb.hidden = !(hasFile && image && startYearState.fileUrl);
    fileIcon.hidden = !(hasFile && !image);
    if (hasFile && image && startYearState.fileUrl) {
      thumb.src = startYearState.fileUrl + "?t=" + Date.now();
      thumb.alt = startYearState.fileName || "合約圖片";
    } else {
      thumb.removeAttribute("src");
    }
    yearInput.value = startYearState.year || startYearState.savedYear || currentYear;
    yearNote.hidden = true;
    yearNote.textContent = "";
    syncStartYearSave();
  };
  paint();

  file.addEventListener("change", async () => {
    const picked = file.files?.[0];
    file.value = "";
    if (!picked) return;
    const name = String(picked.name || "").toLowerCase();
    const okType = /^(image\/(jpeg|png|webp|gif)|application\/pdf)$/.test(picked.type)
      || /\.(jpe?g|png|webp|gif|pdf)$/.test(name);
    if (!okType) {
      toast("請改傳圖片或 PDF", "err");
      return;
    }
    progressBox.hidden = false;
    file.disabled = true;
    const previous = {
      recognized: startYearState.recognized,
      uploaded: startYearState.uploaded,
      year: startYearState.year,
      fileName: startYearState.fileName,
      fileUrl: startYearState.fileUrl,
      mime: startYearState.mime,
    };
    startYearState.note = "";
    paint();
    try {
      const body = new FormData();
      body.append("file", picked);
      const res = await fetch("/api/service-contract", { method: "POST", body, credentials: "same-origin" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "上傳失敗");
      const originalName = pickedContractName(picked);
      const contract = { ...(data.contract || {}), original_name: originalName || data.contract?.original_name || "" };
      if (state.profile) state.profile.service_contract = contract;
      fillStartYearFromContract(contract, { applyRecognizedYear: true });
      if (originalName) startYearState.fileName = originalName;
      if (startYearState.recognized && startYearState.year) toast("年份已填好", "ok");
    } catch (e) {
      Object.assign(startYearState, previous, { note: "" });
      toast(startYearNotice(e.message || e.detail), "err");
    } finally {
      progressBox.hidden = true;
      file.disabled = false;
      paint();
      file.focus();
    }
  });

  return wrap;
}
function platformCaseText() {
  return String(state.profile?.readonly?.["平台上接案"] || "").trim();
}
const caseListOpen = { offcases: false, oncases: false };
function caseRecordLines(text) {
  const raw = String(text || "").trim();
  if (!raw) return [];
  const lines = raw.split(/\n+/).map((line) => line.trim()).filter(Boolean);
  if (lines.length > 1) return lines;
  const numbered = raw.split(/(?=\(\d+\))/).map((line) => line.trim()).filter(Boolean);
  return numbered.length > 1 ? numbered : lines;
}
function caseRecordCount(text) {
  const intervals = parseCaseIntervals(text);
  if (intervals.length) return intervals.length;
  return caseRecordLines(text).length;
}
function caseStatsText(text) {
  return `${caseRecordCount(text)}筆`;
}
function roleCaseCount() {
  const n = Number(roleAmountRow()?.["平台服務量筆數"]);
  return Number.isFinite(n) ? n : 0;
}
function roleCaseStatsText() {
  return `${roleCaseCount()}件`;
}
function casePlainDate(text) {
  const match = String(text || "").trim().replaceAll("-", "/").match(/^(\d{4})\/(\d{1,2})\/(\d{1,2})/);
  if (!match) return null;
  const year = +match[1], month = +match[2], day = +match[3];
  if (typeof Temporal !== "undefined") {
    try { return Temporal.PlainDate.from({ year, month, day }); } catch (e) { return null; }
  }
  if (month < 1 || month > 12 || day < 1 || day > caseDaysInMonth(year, month)) return null;
  return { year, month, day };
}
function caseDateCompare(a, b) {
  if (!a || !b) return 0;
  if (typeof Temporal !== "undefined" && typeof Temporal.PlainDate?.compare === "function" && a.calendarId) {
    return Temporal.PlainDate.compare(a, b);
  }
  return (a.year - b.year) || (a.month - b.month) || (a.day - b.day);
}
function caseMinusYears(date, years) {
  if (!date) return null;
  if (typeof date.subtract === "function") return date.subtract({ years });
  const year = date.year - years;
  const day = Math.min(date.day, caseDaysInMonth(year, date.month));
  return { year, month: date.month, day };
}
function caseGivenDate() {
  return casePlainDate(state.profile?.eval_date)
    || (typeof Temporal !== "undefined" ? Temporal.Now.plainDateISO() : null)
    || casePlainDate(`${new Date().getFullYear()}/${new Date().getMonth() + 1}/${new Date().getDate()}`);
}
function caseRecentYears(key) {
  // 平台上接案看 1 年；平台外接案仍看 2 年。
  return key === "oncases" ? 1 : 2;
}
function roleAmountRow() {
  return (state.roleAmounts || []).find((item) => item.角色 === state.demand)
    || (state.roleAmounts || [])[0]
    || null;
}
function roleUpdateDate() {
  return casePlainDate(roleAmountRow()?.update_datetime);
}
function roleServiceDays() {
  const days = Number(roleAmountRow()?.服務天數);
  return Number.isFinite(days) ? days : null;
}
function scopeTierAmount(domestic, overseas) {
  return state.scope === "海外" ? overseas : domestic;
}
function oncasesTierNode() {
  const days = roleServiceDays();
  const overseas = state.scope === "海外";
  return el("div", { class: "oncases-tier" }, [
    tierLineNode(days == null ? "現在一年內 —" : `現在一年內 ${days}天`),
    tierLineNode(`達到183天+${scopeTierAmount(100, 100)}元`),
    tierLineNode(`達到245天+${scopeTierAmount(150, 150)}元`),
    tierLineNode(`達到274天+${scopeTierAmount(200, 200)}元`),
    tierLineNode(overseas ? `未滿3件${scopeTierAmount(-200, -200)}元` : `未滿2件${scopeTierAmount(-200, -200)}元`, true),
    oncasesNoteLine(overseas ? "(年資超過2年且做滿3件才扣)" : "(年資超過1年且未滿2件才扣)"),
  ]);
}
function caseAnchorDate(key) {
  // 平台上接案以角色表該列的更新時間當現在，不用系統給定日。
  if (key === "oncases") return roleUpdateDate();
  return caseGivenDate();
}
function caseEndIsRecent(endDate, givenDate = caseGivenDate(), years = 2) {
  if (!endDate || !givenDate) return false;
  return caseDateCompare(endDate, caseMinusYears(givenDate, years)) >= 0;
}
function caseDisplayRecords(text, recentYears = 2, given = caseGivenDate()) {
  const records = caseRecordLines(text).map((line) => {
    const match = line.match(/(\d{4})\/(\d{1,2})\/(\d{1,2})\s*~\s*(\d{4})\/(\d{1,2})\/(\d{1,2})(.*)$/);
    if (!match) return { line, start: null, end: null, startText: "", endText: "", tail: "" };
    const startText = caseYmd(+match[1], +match[2], +match[3]);
    const endText = caseYmd(+match[4], +match[5], +match[6]);
    return {
      line,
      start: casePlainDate(startText),
      end: casePlainDate(endText),
      startText,
      endText,
      tail: match[7] || "",
    };
  });
  records.sort((a, b) => {
    if (!a.start || !b.start) return 0;
    return caseDateCompare(b.start, a.start) || caseDateCompare(b.end, a.end);
  });
  return records.map((item, index) => ({
    label: item.start ? `(${pad2(index + 1)}) ${item.startText}~${item.endText}${item.tail}` : item.line,
    recent: item.end ? caseEndIsRecent(item.end, given, recentYears) : false,
    recentYears,
  }));
}
function caseLinesNode(records) {
  return el("div", { class: "case-lines" }, records.map((item) => {
    const years = item.recentYears || 2;
    return el("div", {
      class: "case-line " + (item.recent ? "case-line--recent" : "case-line--old"),
    }, [
      el("span", { text: item.label }),
      el("span", { class: "visually-hidden", text: item.recent ? `，近${years}年` : `，超過${years}年` }),
    ]);
  }));
}
function caseListNode(text, key, className) {
  const records = caseDisplayRecords(text, caseRecentYears(key), caseAnchorDate(key));
  const wrap = el("div", { class: className });
  if (!records.length) return wrap;
  const collapsed = records.length > 3;
  wrap.append(caseLinesNode(collapsed ? records.slice(0, 2) : records));
  if (!collapsed) return wrap;
  const rest = records.slice(2);
  const details = el("details", { class: "case-more" }, [
    el("summary", { "aria-label": `展開其餘 ${rest.length} ${key === "oncases" ? "件" : "筆"}` }, [
      el("span", { class: "case-more__dots", "aria-hidden": "true" }, [
        el("span"), el("span"), el("span"),
      ]),
    ]),
    caseLinesNode(rest),
  ]);
  if (caseListOpen[key]) details.open = true;
  details.addEventListener("toggle", () => {
    caseListOpen[key] = details.open;
    layoutStatusRows();
  });
  wrap.append(details);
  return wrap;
}
function recognizedTenureText() {
  return String(state.profile?.readonly?.["承認年資"] || "").trim();
}
function recognizedTenureNote() {
  return String(state.profile?.readonly?.["承認年資說明"] || "資料來源由{平台外接案, 平台上接案}統計").trim();
}
function terminationText() {
  return String(state.profile?.readonly?.["解約紀錄"] || "").trim();
}
function satisfactionText() {
  return String(state.profile?.readonly?.["客戶滿意度"] || "").trim();
}
function satisfactionNote() {
  return String(state.profile?.readonly?.["客戶滿意度說明"] || "來源：平台客戶評分；時間範圍：近2年").trim();
}
function satisfactionMetaNode() {
  const note = satisfactionNote();
  const splitAt = note.indexOf("；");
  const source = splitAt >= 0 ? note.slice(0, splitAt) : note;
  const range = splitAt >= 0 ? note.slice(splitAt + 1).trim() : "";
  if (!range) return el("p", { class: "value-status__note", text: source });
  const dateStart = range.indexOf("（");
  const rangeLabel = dateStart >= 0 ? range.slice(0, dateStart) : range;
  const rangeDates = dateStart >= 0 ? range.slice(dateStart) : "";
  return el("div", { class: "sat-meta" }, [
    el("p", { class: "sat-meta__source", text: source }),
    el("p", { class: "sat-meta__range", text: rangeDates ? `${rangeLabel}${rangeDates}` : rangeLabel }),
  ]);
}
function satisfactionReviews() {
  const rows = state.profile?.readonly?.["客戶滿意度紀錄"];
  return Array.isArray(rows) ? rows : [];
}
function terminationTierNode() {
  return el("div", { class: "oncases-tier" }, [
    tierLineNode(`近2年0%+${scopeTierAmount(50, 150)}元`),
    tierLineNode(`近2年超過10%${scopeTierAmount(-100, -200)}元`, true),
  ]);
}
function satisfactionTierNode() {
  const overseas = state.scope === "海外";
  return el("div", { class: "oncases-tier" }, [
    tierLineNode(`達到4.5分+${scopeTierAmount(50, 150)}元`),
    tierLineNode(`未滿4分${scopeTierAmount(-100, -200)}元`, true),
    oncasesNoteLine(overseas ? "(年資超過2年且做滿3件才扣)" : "(年資超過1年且未滿2件才扣)"),
  ]);
}
function satisfactionAverageNode() {
  const text = satisfactionText();
  if (!text) return null;
  return el("div", { class: "sat-avg" }, [
    el("p", { class: "sat-avg__label", text: "平均分數" }),
    el("p", { class: "sat-avg__score" }, [
      el("span", { class: "sat-avg__num", text }),
      el("span", { class: "sat-avg__unit", text: "分" }),
    ]),
  ]);
}
const satListOpen = { open: false };
function satisfactionListNode() {
  const reviews = satisfactionReviews();
  if (!reviews.length) return null;
  const lines = reviews.map((item, index) => el("div", { class: "sat-line" }, [
    el("span", { text: item.date ? `(${pad2(index + 1)}) ${item.date}  ${item.score || ""}` : `(${pad2(index + 1)}) ${item.score || ""} 分` }),
  ]));
  const wrap = el("div", { class: "sat-lines" }, lines.slice(0, reviews.length > 3 ? 2 : reviews.length));
  if (reviews.length <= 3) return wrap;
  const rest = lines.slice(2);
  const details = el("details", { class: "case-more" }, [
    el("summary", { "aria-label": `展開其餘 ${rest.length} 筆` }, [
      el("span", { class: "case-more__dots", "aria-hidden": "true" }, [
        el("span"), el("span"), el("span"),
      ]),
    ]),
    el("div", { class: "sat-lines" }, rest),
  ]);
  if (satListOpen.open) details.open = true;
  details.addEventListener("toggle", () => {
    satListOpen.open = details.open;
    layoutStatusRows();
  });
  wrap.append(details);
  return wrap;
}
function terminationNote() {
  return String(state.profile?.readonly?.["解約紀錄說明"] || "來源：合約記錄；時間範圍：全部已解約合約").trim();
}
function terminationCount() {
  return Number(state.profile?.readonly?.["解約紀錄筆數"] || 0);
}
function terminationReasons() {
  const rows = state.profile?.readonly?.["解約原因"];
  return Array.isArray(rows) ? rows.map((item) => String(item || "").trim()).filter(Boolean) : [];
}
function terminationDates() {
  const rows = state.profile?.readonly?.["解約日期"];
  return Array.isArray(rows) ? rows.map((item) => String(item || "").trim()).filter(Boolean) : [];
}
function terminationSummary() {
  return String(state.profile?.readonly?.["解約統計"] || "").trim();
}
function hoursText() {
  return ["可4小時", "可9小時", "可24小時"]
    .filter((name) => fieldText(name))
    .map((name) => FIELD_META[name].label)
    .join("、");
}
function fillStatus(key, hasValue) {
  const status = state.profile?.fill_status?.[key];
  if (status === "empty" || status === "incomplete" || status === "complete") return status;
  return hasValue ? "complete" : "empty";
}
function actionCopy(status) {
  if (status === "empty") return { btn: "補資料", state: "尚未填寫" };
  if (status === "incomplete") return { btn: "加資料", state: "資料不完整" };
  return { btn: "編輯", state: "" };
}
function certRoleRow(label, demand) {
  const certs = fieldText("相關證照名稱");
  const q = quoteFor(demand, state.scope);
  const entry = (q?.entries || []).find((item) => item.item === "缺少所列進修證照");
  const info = state.profile?.cert_by_demand?.[demand] || {};
  const quoteLack = String(entry?.note || "").replace(/^缺：/, "").split("、").map((s) => s.trim()).filter((s) => s && s !== "證照類別都具備");
  const lacking = entry ? quoteLack : (Array.isArray(info.lacking) ? info.lacking.filter(Boolean) : []);
  const status = !certs
    ? "empty"
    : (entry
      ? ((Number(entry.amount) < 0 || lacking.length) ? "incomplete" : "complete")
      : (info.status === "complete" ? "complete" : "incomplete"));
  return {
    key: "cert-" + demand,
    name: `${label}證照`,
    value: certSummary(certs),
    field: "相關證照名稱",
    self: true,
    status,
    lacking: status === "empty" ? [] : lacking,
  };
}
function dataStatusItems() {
  const startYear = fieldText("服務起始年");
  const satText = satisfactionText();
  const onText = platformCaseText();
  const termCount = terminationCount();
  const rows = [
    { key: "start", name: "開始服務年份", value: startYear ? `${startYear}年` : "", field: "服務起始年", statusKey: "服務起始年", self: true },
    { key: "tenure", name: "承認年資", note: recognizedTenureNote(), value: recognizedTenureText() || "0年", self: false, status: "complete", tone: "ok" },
    { key: "offcases", name: "平台外接案", value: fieldText("自訂接案日期"), field: "自訂接案日期", statusKey: "自訂接案日期", self: true, stat: caseStatsText(fieldText("自訂接案日期")), cases: true },
    { key: "oncases", name: "平台上接案", note: "資料來源由{月嫂資料/客服接案日期}統計", value: onText, self: false, status: fillStatus("平台上接案", !!onText), stat: roleCaseStatsText(), cases: true },
    { key: "survey", name: "客戶平均滿意度", note: satisfactionNote(), value: satText, self: false, status: fillStatus("客戶滿意度", !!satText), tone: satText ? "ok" : "gap" },
    { key: "term", name: "因服務者緣故解約率", note: terminationNote(), value: termCount ? terminationText() : "無解約紀錄", self: false, status: "complete", tone: termCount ? "bad" : "ok" },
  ];
  return rows.map((row) => {
    const status = row.status || fillStatus(row.statusKey, !!String(row.value || "").trim());
    return { ...row, status, filled: status !== "empty" };
  });
}
function goFillField(fieldName, title) {
  openFieldDialog(fieldName, title);
}
function actionBtnClass(status) {
  return "value-status__btn"
    + (status === "complete" ? " value-status__btn--edit" : "")
    + (status === "incomplete" ? " value-status__btn--add" : "")
    + (status === "empty" ? " value-status__btn--fill" : "");
}
function layoutStatusRows() {
  const root = $("#value-root");
  if (!root) return;
  root.querySelectorAll(".value-status__row").forEach((row) => {
    const stateEl = row.querySelector(".value-status__state");
    const btn = row.querySelector(".value-status__btn");
    if (!stateEl || !btn) return;
    row.classList.remove("value-status__row--stack");
    if (!row.getClientRects().length) return;
    const line = parseFloat(getComputedStyle(stateEl).lineHeight) || 22;
    const lines = stateEl.getBoundingClientRect().height / line;
    const overflows = stateEl.scrollWidth > stateEl.clientWidth + 1
      || [...stateEl.querySelectorAll(".case-lines")].some((item) => item.scrollWidth > item.clientWidth + 1);
    if (lines > 2.2 || overflows) row.classList.add("value-status__row--stack");
  });
}
let statusRowObserver;
function watchStatusRows() {
  const root = $("#value-root");
  if (!root || statusRowObserver) return;
  statusRowObserver = new ResizeObserver(() => layoutStatusRows());
  statusRowObserver.observe(root);
}
function monthKey(date) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`;
}
function peakNet(points) {
  if (!points.length) return null;
  return Math.max(...points.map((p) => Number(p.net) || 0));
}
function monthBars(scope) {
  const now = new Date();
  const byMonth = new Map(historyFor(scope).map((p) => [String(p.month || ""), p]));
  const bars = [];
  for (let i = 11; i >= 0; i -= 1) {
    const date = new Date(now.getFullYear(), now.getMonth() - i, 1);
    const month = monthKey(date);
    const point = byMonth.get(month);
    const label = `${date.getMonth() + 1}月`;
    bars.push({
      key: month,
      label,
      has: !!point,
      net: point ? Number(point.net) || 0 : null,
    });
  }
  return bars;
}
function yearBars(scope) {
  const yearNow = new Date().getFullYear();
  const points = historyFor(scope);
  return [yearNow - 2, yearNow - 1, yearNow].map((year) => {
    const inYear = points.filter((p) => String(p.month || "").startsWith(String(year)));
    const net = peakNet(inYear);
    return { key: String(year), label: `${year}年`, has: net !== null, net };
  });
}
function amountLabel(net) {
  return `${net > 0 ? "+" : ""}${net}`;
}
function trendBars(scope) {
  return state.trend === "3y" ? yearBars(scope) : monthBars(scope);
}
function sharedTrendScale() {
  const recorded = ["國內", "海外"].flatMap((item) => trendBars(item).filter((bar) => bar.has));
  return {
    maxPos: Math.max(0, ...recorded.map((bar) => bar.net)),
    maxNeg: Math.max(0, ...recorded.map((bar) => -bar.net)),
  };
}
function renderTrend(scope) {
  const yearly = state.trend === "3y";
  const bars = trendBars(scope);
  const { maxPos, maxNeg } = sharedTrendScale();
  const fig = el("figure", { class: "value-chart" });
  const pick = el("div", { class: "value-chart__pick" });
  const select = el("select", { id: "trend-range", name: "trend-range" });
  [["近12個月成長", "12m"], ["近3年成長", "3y"]].forEach(([text, value]) => {
    const option = el("option", { value, text });
    if (value === state.trend) option.selected = true;
    select.append(option);
  });
  select.addEventListener("change", () => {
    state.trend = select.value === "3y" ? "3y" : "12m";
    renderValue();
    announce(state.trend === "3y" ? "已改看近3年成長" : "已改看近12個月成長");
    $("#trend-range")?.focus();
  });
  pick.append(
    el("label", { for: "trend-range", class: "visually-hidden", text: "成長期間" }),
    select,
    el("span", { class: "value-chart__unit", text: "(元/日)" }),
  );
  fig.append(pick);
  fig.append(el("p", {
    class: "value-chart__note",
    id: "trend-note",
    text: yearly ? "每年顯示該年最高加值。" : "每月顯示該月最高加值。",
  }));
  select.setAttribute("aria-describedby", "trend-note");
  const list = el("ol", { class: "value-bars" + (yearly ? "" : " value-bars--months"), role: "list" });
  bars.forEach((bar) => {
    const kind = !bar.has ? "empty" : bar.net < 0 ? "neg" : bar.net === 0 ? "zero" : "pos";
    const ratio = kind === "pos" ? bar.net / Math.max(maxPos, 1)
      : kind === "neg" ? Math.abs(bar.net) / Math.max(maxNeg, 1)
      : 0;
    const item = el("li", { class: "value-bar value-bar--" + kind });
    item.style.setProperty("--bar", String(ratio));
    item.setAttribute("aria-label", bar.has ? `${bar.label} ${amountLabel(bar.net)} 元/日` : `${bar.label} 尚無紀錄`);
    const plot = el("div", { class: "value-bar__plot" }, [
      el("div", { class: "value-bar__col" }),
    ]);
    if (bar.has) plot.append(el("span", { class: "value-bar__amt", text: amountLabel(bar.net) }));
    item.append(plot, el("span", { class: "value-bar__year", text: bar.label }));
    list.append(item);
  });
  fig.append(list);
  return fig;
}
function choiceGroup(name, label, options, current, onPick, extraClass = "") {
  const legendId = name + "-legend";
  const group = el("div", { class: "scope-switch" + (extraClass ? " " + extraClass : ""), role: "radiogroup", "aria-labelledby": legendId });
  options.forEach(([text, value]) => {
    const input = el("input", { type: "radio", name, value });
    if (value === current) input.checked = true;
    input.addEventListener("change", () => { if (input.checked) onPick(value); });
    group.append(el("label", {}, [input, el("span", { text })]));
  });
  return el("fieldset", { class: "value-pick" + (extraClass ? " " + extraClass : "") }, [
    el("legend", { id: legendId, text: label }),
    group,
  ]);
}
function renderValue() {
  const root = $("#value-root"); root.replaceChildren();
  const header = createHealthHeader();
  if (header) root.append(header);
  const q = quoteFor(state.demand, state.scope);
  const picks = el("div", { class: "value-picks" }, [
    el("div", { class: "value-picks__pair" }, [
      choiceGroup("value-scope", "地區", [["國內", "國內"], ["海外", "海外"]], state.scope, (value) => { state.scope = value; renderValue(); }, "value-pick--scope"),
    ]),
    choiceGroup("value-role", "角色", ROLES, state.demand, (value) => { state.demand = value; renderValue(); }, "value-pick--roles"),
  ]);
  if (!q) {
    root.append(el("div", { class: "card net-hero" }, [
      picks,
      el("p", { class: "loading", text: "這個角色還沒有加值資料。" }),
    ]));
    return;
  }

  root.append(el("div", { class: "card net-hero" }, [
    picks,
    el("p", { class: "net-hero__cap", text: `${roleLabel(state.demand)}・${state.scope}` }),
    el("p", { class: "net-hero__cap", text: "您目前每天的個人加值" }),
    el("div", {}, [
      el("span", { class: "net-hero__val", text: (roleTotalAmount() >= 0 ? "+" : "") + roleTotalAmount() }),
      el("span", { class: "net-hero__unit", text: " 元/日" }),
    ]),
    el("p", { class: "net-hero__lead", text: "把資料寫正確、寫完整，金額會依最新資料重新計算。" }),
  ]));

  root.append(el("div", { class: "card" }, [renderTrend(state.scope)]));

  const items = dataStatusItems();
  const statusRow = (item) => {
    const copy = actionCopy(item.status);
    const lack = Array.isArray(item.lacking) && item.lacking.length ? `還缺：${item.lacking.join("、")}` : "";
    const stateText = item.status === "complete"
      ? (item.value || (item.self ? "已帶出" : "已有平台資料"))
      : (item.status === "incomplete"
        ? [item.value || "已有部分資料", lack].filter(Boolean).join("。")
        : (item.self ? "尚未填寫" : "尚無平台資料"));
    const tone = item.tone || (item.status === "complete" ? "ok" : "gap");
    const stateClass = "value-status__state"
      + (tone === "ok" ? " value-status__state--ok" : "")
      + (tone === "bad" ? " value-status__state--bad" : "")
      + (tone === "gap" ? " value-status__state--gap" : "");
    const stateNode = item.key === "term" && terminationCount()
      ? el("div", { class: stateClass }, [
        el("ul", { class: "value-status__reasons" }, terminationReasons().map((reason) => el("li", { text: reason }))),
        el("p", { class: "value-status__summary", text: terminationSummary() || `${terminationCount()}筆 | ${terminationDates().join("、")}` }),
      ])
      : (item.cases && item.status === "complete"
        ? caseListNode(item.value, item.key, stateClass)
        : el("div", { class: stateClass, text: stateText }));
    const row = el("li", {
      class: "value-status__row"
        + (item.key === "start" ? " value-status__row--start" : "")
        + (item.key === "oncases" ? " value-status__row--oncases" : "")
        + (item.key === "survey" ? " value-status__row--survey" : "")
        + (item.key === "term" ? " value-status__row--term" : ""),
    }, item.key === "start"
      ? [
          el("div", { class: "value-status__name", text: item.name }),
          startYearMoneyNode(),
          el("div", { class: "value-status__copy" }, [
            startYearTierNode(),
            stateNode,
          ]),
        ]
      : item.key === "oncases"
      ? [
          el("div", { class: "value-status__name", text: item.name }),
          cardAmountNode(roleCardAmount("平台服務量")),
          el("div", { class: "value-status__copy" }, [
            oncasesTierNode(),
            item.note ? el("p", { class: "value-status__note", text: item.note }) : null,
            item.stat ? el("p", { class: "value-status__stat", text: item.stat }) : null,
            stateNode,
          ]),
        ]
      : item.key === "survey"
      ? [
          el("div", { class: "value-status__name", text: item.name }),
          cardAmountNode(roleCardAmount("滿意度")),
          el("div", { class: "value-status__copy" }, [
            satisfactionTierNode(),
            satisfactionMetaNode(),
            satisfactionAverageNode(),
            satisfactionListNode() || stateNode,
          ]),
        ]
      : item.key === "term"
      ? [
          el("div", { class: "value-status__name", text: item.name }),
          cardAmountNode(roleCardAmount("合約")),
          el("div", { class: "value-status__copy" }, [
            terminationTierNode(),
            item.note ? el("p", { class: "value-status__note", text: item.note }) : null,
            item.stat ? el("p", { class: "value-status__stat", text: item.stat }) : null,
            stateNode,
          ]),
        ]
      : [
          el("div", { class: "value-status__copy" }, [
            el("div", { class: "value-status__name", text: item.name }),
            item.note ? el("p", { class: "value-status__note", text: item.note }) : null,
            item.stat ? el("p", { class: "value-status__stat", text: item.stat }) : null,
            stateNode,
          ]),
        ]);
    if (item.self) {
      const btn = el("button", { type: "button", class: actionBtnClass(item.status), text: copy.btn });
      btn.setAttribute("aria-label", `${copy.btn}：${item.name}`);
      btn.addEventListener("click", () => goFillField(item.field, item.name));
      row.append(btn);
    }
    return row;
  };

  const list = el("ol", { class: "value-status", role: "list" }, items.map(statusRow));
  root.append(el("div", { class: "card" }, [
    el("h2", { text: "資料寫對了嗎" }),
    el("p", { class: "hint", text: "順序固定。看按鈕就知道要不要點進去：紅色「補資料」是還沒寫，棕色「加資料」是還不完整，紫色外框「編輯」是已寫完整、仍可再改。平台外接案可以自己填；平台上接案、客戶滿意度和解約由平台記錄，不能自己改。" }),
    list,
  ]));
  root.append(certCard({ showValue: true }));
  watchStatusRows();
  requestAnimationFrame(layoutStatusRows);
}

const fieldDialogState = { field: "", original: "", askingLeave: false };
function dialogControl() {
  return document.querySelector("#field-dialog-form [name]:not([type=file])");
}
function dialogValue() {
  if (fieldDialogState.field === "相關證照名稱") {
    return String(certItems().length) + "|" + fieldText("相關證照名稱");
  }
  if (fieldDialogState.field === "服務起始年") {
    return startYearState.recognized ? startYearState.year : String(fieldDialogState.original || "");
  }
  if (fieldDialogState.field === "自訂接案日期") return serializeCaseIntervals(caseEditor.intervals);
  const ctl = dialogControl();
  if (!ctl) return "";
  const raw = ctl.value.trim();
  return ctl.type === "date" ? fromDateInput(raw) : raw;
}
function setDialogLeave(asking) {
  fieldDialogState.askingLeave = asking;
  const note = $("#field-dialog-leave");
  const cancel = $("#field-dialog-cancel");
  const save = $("#field-dialog-save");
  if (note) note.hidden = !asking;
  if (cancel) cancel.textContent = asking ? "繼續編輯" : "取消";
  if (save) {
    save.textContent = asking ? "離開" : (fieldDialogState.field === "相關證照名稱" ? "完成" : "儲存並重算");
    if (asking) save.disabled = false;
    else syncStartYearSave();
  }
  if (asking) cancel?.focus();
}
function closeFieldDialog() {
  const dialog = $("#field-dialog");
  setDialogLeave(false);
  const save = $("#field-dialog-save");
  if (save) save.disabled = false;
  if (dialog?.open) dialog.close();
}
function requestCloseFieldDialog() {
  if (fieldDialogState.field === "相關證照名稱") {
    closeFieldDialog();
    return;
  }
  if (dialogValue() !== fieldDialogState.original) {
    setDialogLeave(true);
    return;
  }
  closeFieldDialog();
}
const caseEditor = { intervals: [], pendingDelete: -1, year: 2026, month: 12, start: "" };
function pad2(n) { return String(n).padStart(2, "0"); }
function caseYmd(year, month, day) { return `${year}/${pad2(month)}/${pad2(day)}`; }
function caseLeap(year) { return year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0); }
function caseDaysInMonth(year, month) {
  if (typeof Temporal !== "undefined") return Temporal.PlainYearMonth.from({ year, month, calendar: "iso8601" }).daysInMonth;
  return [31, caseLeap(year) ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1];
}
function caseWeekday(year, month, day) {
  if (typeof Temporal !== "undefined") return Temporal.PlainDate.from({ year, month, day }).dayOfWeek % 7;
  const offsets = [0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4];
  const y = month < 3 ? year - 1 : year;
  return (y + Math.floor(y / 4) - Math.floor(y / 100) + Math.floor(y / 400) + offsets[month - 1] + day) % 7;
}
function shiftCaseMonth(year, month, delta) {
  if (typeof Temporal !== "undefined") {
    const next = Temporal.PlainYearMonth.from({ year, month, calendar: "iso8601" }).add({ months: delta });
    return { year: next.year, month: next.month };
  }
  const next = month + delta;
  if (next < 1) return { year: year - 1, month: 12 };
  if (next > 12) return { year: year + 1, month: 1 };
  return { year, month: next };
}
async function ensureTemporal() {
  if (typeof Temporal !== "undefined") return;
  try {
    const module = await import("https://esm.sh/temporal-polyfill");
    globalThis.Temporal = module.Temporal;
  } catch (e) { /* 沒有 Temporal 時改用整數年月日計算 */ }
}
function parseCaseIntervals(text) {
  const out = [];
  const re = /(\d{4})\/(\d{1,2})\/(\d{1,2})\s*~\s*(\d{4})\/(\d{1,2})\/(\d{1,2})/g;
  let match;
  while ((match = re.exec(String(text || "")))) {
    const start = caseYmd(+match[1], +match[2], +match[3]);
    const end = caseYmd(+match[4], +match[5], +match[6]);
    if (end >= start) out.push({ start, end });
  }
  return out;
}
function serializeCaseIntervals(list) {
  return list.map((item, i) => `(${pad2(i + 1)}) ${item.start}~${item.end}`).join("\n");
}
function renderCaseEditor() {
  const body = $("#field-dialog-body");
  if (!body) return;
  const count = caseEditor.intervals.length;
  const list = count
    ? el("ol", { class: "case-editor__list", role: "list" }, caseEditor.intervals.map((item, index) => {
      const range = `${item.start}~${item.end}`;
      const del = el("button", { type: "button", class: "case-card__del", "aria-label": `刪除 ${range}` }, [
        el("span", { "aria-hidden": "true", text: "×" }),
      ]);
      del.addEventListener("click", () => askDeleteCase(index));
      return el("li", {}, [
        el("article", { class: item.fresh ? "case-card case-card--new" : "case-card" }, [
          el("header", {}, [
            el("p", { class: "case-card__index", text: pad2(index + 1) }),
            el("h2", { class: "visually-hidden", text: `第 ${index + 1} 筆` }),
            item.fresh ? el("span", { class: "case-card__new", text: "新" }) : null,
          ]),
          el("dl", { class: "case-card__dates" }, [
            el("div", {}, [el("dt", { class: "visually-hidden", text: "開始" }), el("dd", { text: item.start })]),
            el("div", {}, [
              el("span", { class: "case-card__sep", "aria-hidden": "true", text: "~" }),
              el("dt", { class: "visually-hidden", text: "結束" }),
              el("dd", { text: item.end }),
            ]),
          ]),
          el("footer", {}, [del]),
        ]),
      ]);
    }))
    : el("p", { class: "case-editor__empty", text: "目前還沒有平台外接案。" });
  const add = el("button", { type: "button", class: "case-editor__add", id: "case-editor-add" }, [
    el("span", { "aria-hidden": "true", text: "＋" }),
    "新增",
  ]);
  add.addEventListener("click", openCaseCalendar);
  body.replaceChildren(el("div", { class: "case-editor" }, [
    el("p", { class: "case-editor__meta", text: count ? `目前共 ${count} 筆` : "還沒有紀錄" }),
    el("p", { class: "hint", text: "一筆時間區間一張卡片。按「新增」後，在月曆上點兩下即可加入。" }),
    list,
    add,
  ]));
}
function askDeleteCase(index) {
  const item = caseEditor.intervals[index];
  const dialog = $("#case-delete-dialog");
  const text = $("#case-delete-text");
  if (!item || !dialog) return;
  caseEditor.pendingDelete = index;
  if (text) text.textContent = `${item.start}~${item.end}`;
  dialog.returnValue = "";
  dialog.showModal();
}
function openCaseCalendar() {
  const dialog = $("#case-cal-dialog");
  if (!dialog) return;
  if (typeof Temporal !== "undefined") {
    const today = Temporal.Now.plainDateISO();
    caseEditor.year = today.year;
    caseEditor.month = today.month;
  } else {
    const now = new Date();
    caseEditor.year = now.getFullYear();
    caseEditor.month = now.getMonth() + 1;
  }
  caseEditor.start = "";
  renderCaseCalendar();
  dialog.showModal();
  $("#case-cal-body .case-cal__day:not(:disabled)")?.focus();
}
function renderCaseCalendar() {
  const body = $("#case-cal-body");
  const hint = $("#case-cal-hint");
  if (!body) return;
  if (hint) hint.textContent = caseEditor.start
    ? `已選開始日期 ${caseEditor.start}。請再點結束日期。`
    : "請先點開始日期，再點結束日期。點第二下會自動新增一筆。";
  const prev = el("button", { type: "button", class: "case-cal__nav", "aria-label": "上一個月" }, ["‹"]);
  const next = el("button", { type: "button", class: "case-cal__nav", "aria-label": "下一個月" }, ["›"]);
  prev.addEventListener("click", () => {
    const moved = shiftCaseMonth(caseEditor.year, caseEditor.month, -1);
    caseEditor.year = moved.year; caseEditor.month = moved.month;
    renderCaseCalendar();
    $("#case-cal-body .case-cal__nav")?.focus();
  });
  next.addEventListener("click", () => {
    const moved = shiftCaseMonth(caseEditor.year, caseEditor.month, 1);
    caseEditor.year = moved.year; caseEditor.month = moved.month;
    renderCaseCalendar();
    $("#case-cal-body .case-cal__nav:last-of-type")?.focus();
  });
  const second = shiftCaseMonth(caseEditor.year, caseEditor.month, 1);
  body.replaceChildren(el("div", { class: "case-cal" }, [
    el("div", { class: "case-cal__bar" }, [prev, el("span", { text: "左右可換月" }), next]),
    el("div", { class: "case-cal__months" }, [
      caseMonthGrid(caseEditor.year, caseEditor.month),
      caseMonthGrid(second.year, second.month),
    ]),
  ]));
}
function caseMonthGrid(year, month) {
  const days = caseDaysInMonth(year, month);
  const lead = caseWeekday(year, month, 1);
  const cells = [];
  for (let i = 0; i < lead; i += 1) cells.push(el("span", { "aria-hidden": "true" }));
  for (let day = 1; day <= days; day += 1) {
    const value = caseYmd(year, month, day);
    const btn = el("button", {
      type: "button",
      class: "case-cal__day",
      "aria-label": `${year}年${month}月${day}日`,
      "aria-pressed": caseEditor.start === value ? "true" : "false",
    }, [String(day)]);
    if (caseEditor.start && value > caseEditor.start) btn.classList.add("is-in");
    btn.addEventListener("click", () => pickCaseDay(value));
    cells.push(btn);
  }
  return el("section", { class: "case-cal__month" }, [
    el("h2", { text: `${year}年${month}月` }),
    el("div", { class: "case-cal__week" }, ["日", "一", "二", "三", "四", "五", "六"].map((name) => el("span", { text: name }))),
    el("div", { class: "case-cal__grid" }, cells),
  ]);
}
function pickCaseDay(value) {
  if (!caseEditor.start) {
    caseEditor.start = value;
    renderCaseCalendar();
    $("#case-cal-body .case-cal__day[aria-pressed='true']")?.focus();
    announce(`已選開始日期 ${value}`);
    return;
  }
  const start = value < caseEditor.start ? value : caseEditor.start;
  const end = value < caseEditor.start ? caseEditor.start : value;
  caseEditor.intervals.push({ start, end, fresh: true });
  caseEditor.start = "";
  $("#case-cal-dialog")?.close();
  renderCaseEditor();
  announce(`已新增 ${start}~${end}`);
  $("#case-editor-add")?.focus();
}
function initCaseDialogs() {
  $("#case-cal-cancel")?.addEventListener("click", () => $("#case-cal-dialog")?.close());
  $("#case-delete-dialog")?.addEventListener("close", () => {
    const dialog = $("#case-delete-dialog");
    const index = caseEditor.pendingDelete;
    caseEditor.pendingDelete = -1;
    if (dialog?.returnValue === "delete" && index >= 0) {
      caseEditor.intervals.splice(index, 1);
      renderCaseEditor();
      announce("已刪除這筆時間區間");
      $("#case-editor-add")?.focus();
    }
    if (dialog) dialog.returnValue = "";
  });
}
function openFieldDialog(fieldName, title) {
  const dialog = $("#field-dialog");
  const body = $("#field-dialog-body");
  const heading = $("#field-dialog-title");
  if (!dialog || !body || !state.profile || !FIELD_META[fieldName]) return;
  fieldDialogState.field = fieldName;
  fieldDialogState.original = fieldName === "相關證照名稱"
    ? (String(certItems().length) + "|" + fieldText("相關證照名稱"))
    : String(state.profile.fields?.[fieldName] ?? "");
  setDialogLeave(false);
  const errBox = $("#field-dialog-error");
  if (errBox) { errBox.hidden = true; errBox.textContent = ""; }
  heading.textContent = title || FIELD_META[fieldName]?.label || "編輯資料";
  if (fieldName === "相關證照名稱") {
    body.replaceChildren(certBoard("d_cert_"));
    const save = $("#field-dialog-save");
    if (save) save.textContent = "完成";
    if (!dialog.open) dialog.showModal();
    $("#d_cert_file")?.focus();
    return;
  }
  if (fieldName === "自訂接案日期") {
    caseEditor.intervals = parseCaseIntervals(fieldDialogState.original);
    fieldDialogState.original = serializeCaseIntervals(caseEditor.intervals);
    renderCaseEditor();
    const save = $("#field-dialog-save");
    if (save) { save.disabled = false; save.textContent = "儲存並重算"; }
    if (!dialog.open) dialog.showModal();
    $("#case-editor-add")?.focus();
    return;
  }
  if (fieldName === "服務起始年") {
    startYearState.recognized = false;
    startYearState.uploaded = false;
    startYearState.savedYear = String(state.profile.fields?.["服務起始年"] || "");
    startYearState.year = startYearState.savedYear;
    heading.textContent = "開始服務年份";
    body.replaceChildren(startYearPanel("d_"));
    const save = $("#field-dialog-save");
    if (save) { save.disabled = !startYearState.recognized; save.textContent = "儲存並重算"; }
    if (!dialog.open) dialog.showModal();
    $("#d_contract_file")?.focus();
    return;
  }
  body.replaceChildren(fieldNode(fieldName, state.profile, "d_"));
  const save = $("#field-dialog-save");
  if (save) { save.disabled = false; save.textContent = "儲存並重算"; }
  const control = dialogControl();
  if (control) control.setAttribute("autofocus", "");
  if (!dialog.open) dialog.showModal();
  control?.focus();
}
async function saveFieldDialog(e) {
  e.preventDefault();
  if (fieldDialogState.askingLeave) {
    closeFieldDialog();
    return;
  }
  if (fieldDialogState.field === "相關證照名稱") {
    closeFieldDialog();
    return;
  }
  if (fieldDialogState.field === "服務起始年" && !startYearState.recognized) {
    const errBox = $("#field-dialog-error");
    if (errBox) { errBox.hidden = false; errBox.textContent = "請先上傳合約。"; }
    return;
  }
  const form = e.currentTarget;
  if (!form.checkValidity()) {
    form.reportValidity();
    const errBox = $("#field-dialog-error");
    if (errBox) { errBox.hidden = false; errBox.textContent = "有欄位格式不正確，請看紅色提示。"; }
    return;
  }
  const save = $("#field-dialog-save");
  if (save) { save.disabled = true; save.textContent = "儲存中…"; }
  try {
    const yearField = fieldDialogState.field === "服務起始年";
    const datesField = fieldDialogState.field === "自訂接案日期";
    const r = yearField
      ? await api("/api/profile/start-year", { method: "POST", body: JSON.stringify({ year: dialogValue() }) })
      : datesField
        ? await api("/api/profile/custom-dates", { method: "POST", body: JSON.stringify({ dates: dialogValue() }) })
        : await api("/api/profile", { method: "PUT", body: JSON.stringify({ fields: { [fieldDialogState.field]: dialogValue() } }) });
    state.card = r.healthcard || state.card;
    state.quotes = r.quote || state.quotes;
    applyRoleAmounts(r);
    if (r.history) state.history = r.history;
    const profile = await api("/api/profile").catch(() => null);
    if (profile) state.profile = profile;
    renderCard(); renderValue(); renderEdit();
    closeFieldDialog();
    toast("已儲存，已依最新資料重新計算", "ok");
  } catch (err) {
    const errBox = $("#field-dialog-error");
    if (errBox) { errBox.hidden = false; errBox.textContent = err.detail || "儲存失敗，請稍後再試。"; }
    toast(err.detail || "儲存失敗，請稍後再試。", "err");
  } finally {
    if (save) {
      save.textContent = fieldDialogState.askingLeave ? "離開" : "儲存並重算";
      save.disabled = fieldDialogState.field === "服務起始年" && !fieldDialogState.askingLeave && !startYearState.recognized;
    }
  }
}
const ROLE_PRESENT = "待認證";
let headerMenuEnter = false;
function headerMenuIsOpen() {
  const menu = $("#hc-edit-menu");
  if (!menu) return false;
  if (menu.hasAttribute("popover")) return menu.matches(":popover-open");
  return !menu.hidden;
}
function closeHeaderMenu() {
  const menu = $("#hc-edit-menu");
  if (menu?.matches?.(":popover-open")) menu.hidePopover();
  else if (menu) menu.hidden = true;
}
function bindHeaderMenuDismiss() {
  if (bindHeaderMenuDismiss.bound) return;
  bindHeaderMenuDismiss.bound = true;
  document.addEventListener("pointerdown", (event) => {
    if (!headerMenuIsOpen()) return;
    const menu = $("#hc-edit-menu");
    const trigger = $("#hc-edit-btn");
    if (menu?.contains(event.target) || trigger?.contains(event.target)) return;
    closeHeaderMenu();
  }, true);
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !headerMenuIsOpen()) return;
    event.preventDefault();
    closeHeaderMenu();
    $("#hc-edit-btn")?.focus();
  });
}
function placeHeaderMenu(trigger, menu) {
  if (CSS.supports("position-area: block-end")) return;
  const box = trigger.getBoundingClientRect();
  const width = menu.offsetWidth || 144;
  const height = menu.offsetHeight || 140;
  let left = box.right - width;
  let top = box.bottom + 6;
  if (left < 8) left = 8;
  if (left + width > innerWidth - 8) left = Math.max(8, innerWidth - width - 8);
  if (top + height > innerHeight - 8) top = Math.max(8, box.top - height - 6);
  menu.style.position = "fixed";
  menu.style.inset = "auto";
  menu.style.margin = "0";
  menu.style.left = `${left}px`;
  menu.style.top = `${top}px`;
}
function bindHeaderMenu(trigger, menu) {
  bindHeaderMenuDismiss();
  const group = menu.querySelector("[focusgroup]");
  const items = () => [...group.querySelectorAll("button")];
  const nativePopover = Object.hasOwn(HTMLElement.prototype, "popover");
  const nativeInvoker = "commandForElement" in HTMLButtonElement.prototype;
  const nativeFocusGroup = "focusGroup" in HTMLElement.prototype;
  if (!nativePopover) {
    menu.removeAttribute("popover");
    menu.hidden = true;
  }
  if (!nativeInvoker) {
    trigger.removeAttribute("commandfor");
    trigger.removeAttribute("command");
    trigger.addEventListener("click", () => {
      if (!nativePopover) {
        const open = menu.hidden;
        menu.hidden = !open;
        trigger.setAttribute("aria-expanded", open ? "true" : "false");
        if (open) {
          placeHeaderMenu(trigger, menu);
          if (headerMenuEnter) items()[0]?.focus();
        }
        headerMenuEnter = false;
        return;
      }
      if (menu.matches(":popover-open")) menu.hidePopover();
      else menu.showPopover({ source: trigger });
    });
  }
  if (!nativeFocusGroup) {
    group.setAttribute("role", "menu");
    items().forEach((item) => item.setAttribute("role", "menuitem"));
  }
  group.addEventListener("keydown", (event) => {
    const arrows = !nativeFocusGroup && ["ArrowDown", "ArrowUp"].includes(event.key);
    if (!arrows && event.key !== "Home" && event.key !== "End") return;
    const list = items();
    const current = list.indexOf(document.activeElement);
    if (current < 0) return;
    const next = event.key === "Home" ? 0 : event.key === "End" ? list.length - 1
      : (current + (event.key === "ArrowUp" ? -1 : 1) + list.length) % list.length;
    event.preventDefault();
    list[next].focus({ preventScroll: true });
  });
  trigger.addEventListener("pointerdown", () => { headerMenuEnter = false; });
  trigger.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      headerMenuEnter = true;
      return;
    }
    if (event.key !== "ArrowDown") return;
    event.preventDefault();
    headerMenuEnter = true;
    if (nativePopover) {
      if (!menu.matches(":popover-open")) {
        if (nativeInvoker) trigger.click();
        else menu.showPopover({ source: trigger });
      }
    } else if (menu.hidden) {
      menu.hidden = false;
      trigger.setAttribute("aria-expanded", "true");
      placeHeaderMenu(trigger, menu);
    }
    items()[0]?.focus();
    headerMenuEnter = false;
  });
  menu.addEventListener("toggle", (event) => {
    const open = event.newState === "open";
    trigger.setAttribute("aria-expanded", open ? "true" : "false");
    if (!open) return;
    placeHeaderMenu(trigger, menu);
    if (headerMenuEnter) items()[0]?.focus();
    headerMenuEnter = false;
  });
  items()[0].addEventListener("click", () => { closeHeaderMenu(); openRoleDialog(); });
  items()[1].addEventListener("click", () => { closeHeaderMenu(); openPhotoDialog(); });
  items()[2].addEventListener("click", () => { closeHeaderMenu(); openMemberDialog(); });
}
const photoDialogState = { previewUrl: "", askingDelete: false };
function currentPhotoUrl() {
  return String(state.card?.header?.photo_url || state.me?.picture_url || "").trim();
}
function uploadedPhotoUrl() {
  return String(state.card?.header?.photo_url || "").trim();
}
function setPhotoPreview(url, caption) {
  const img = $("#photo-dialog-img");
  const ph = $("#photo-dialog-ph");
  const cap = $("#photo-dialog-caption");
  if (!img || !ph || !cap) return;
  if (url) {
    img.src = url;
    img.hidden = false;
    ph.hidden = true;
  } else {
    img.removeAttribute("src");
    img.hidden = true;
    ph.hidden = false;
  }
  cap.textContent = caption;
}
function revokePhotoPreview() {
  if (photoDialogState.previewUrl) {
    URL.revokeObjectURL(photoDialogState.previewUrl);
    photoDialogState.previewUrl = "";
  }
}
function setPhotoDeleteAsk(asking) {
  photoDialogState.askingDelete = asking;
  const leave = $("#photo-dialog-leave");
  const close = $("#photo-dialog-close");
  const del = $("#photo-dialog-delete");
  if (leave) leave.classList.toggle("is-visible", asking);
  if (close) close.textContent = asking ? "取消刪除" : "關閉";
  if (del) del.textContent = asking ? "確定刪除" : "刪除大頭貼";
}
function refreshPhotoDialog() {
  const url = currentPhotoUrl();
  setPhotoPreview(url, url ? "目前的大頭貼" : "目前尚未設定大頭貼");
  const del = $("#photo-dialog-delete");
  if (del) del.disabled = !uploadedPhotoUrl();
  setPhotoDeleteAsk(false);
}
function applyPhotoUrl(url) {
  if (state.card?.header) state.card.header.photo_url = url || "";
  renderCard();
  renderValue();
}
function openPhotoDialog() {
  const dialog = $("#photo-dialog");
  const err = $("#photo-dialog-error");
  if (!dialog) return;
  if (err) { err.hidden = true; err.textContent = ""; }
  revokePhotoPreview();
  refreshPhotoDialog();
  if (!dialog.open) dialog.showModal();
  $("#photo-dialog-file")?.focus();
}
async function uploadPhotoFile(file) {
  const err = $("#photo-dialog-error");
  if (err) { err.hidden = true; err.textContent = ""; }
  revokePhotoPreview();
  photoDialogState.previewUrl = URL.createObjectURL(file);
  setPhotoPreview(photoDialogState.previewUrl, "預覽中，正在上傳…");
  const body = new FormData();
  body.append("file", file);
  try {
    const res = await fetch("/api/photo", { method: "POST", body, credentials: "same-origin" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "上傳失敗");
    applyPhotoUrl(data.photo_url);
    revokePhotoPreview();
    setPhotoPreview(data.photo_url + "?t=" + Date.now(), "目前的大頭貼");
    const del = $("#photo-dialog-delete");
    if (del) del.disabled = false;
    toast("大頭貼已更新", "ok");
  } catch (e) {
    revokePhotoPreview();
    refreshPhotoDialog();
    if (err) { err.hidden = false; err.textContent = e.message || "上傳失敗，請稍後再試。"; }
  }
}
async function deletePhoto() {
  const err = $("#photo-dialog-error");
  const del = $("#photo-dialog-delete");
  if (!uploadedPhotoUrl()) return;
  if (!photoDialogState.askingDelete) {
    setPhotoDeleteAsk(true);
    del?.focus();
    return;
  }
  if (err) { err.hidden = true; err.textContent = ""; }
  if (del) { del.disabled = true; del.textContent = "刪除中…"; }
  try {
    await api("/api/photo", { method: "DELETE" });
    applyPhotoUrl("");
    refreshPhotoDialog();
    toast("大頭貼已刪除", "ok");
  } catch (e) {
    if (err) { err.hidden = false; err.textContent = e.detail || "刪除失敗，請稍後再試。"; }
    setPhotoDeleteAsk(false);
    if (del) del.disabled = !uploadedPhotoUrl();
  }
}
function openRoleDialog() {
  const dialog = $("#role-dialog");
  const body = $("#role-dialog-body");
  const err = $("#role-dialog-error");
  if (!dialog || !body) return;
  if (err) { err.hidden = true; err.textContent = ""; }
  const roles = Array.isArray(state.card?.header?.roles) ? state.card.header.roles : [];
  const fieldset = el("fieldset", { class: "role-picks" }, [
    el("legend", { text: "服務角色" }),
    ...roles.map((role) => {
      const id = "role-pick-" + role.role;
      const miss = roleMissingCount(role.role);
      const level = String(role.level || "").trim() || "無";
      const input = el("input", {
        type: "checkbox",
        id,
        name: role.role,
        value: "1",
        "aria-describedby": "role-dialog-hint",
      });
      if (role.lit) input.checked = true;
      return el("label", { class: "role-pick", for: id }, [
        input,
        el("span", { text: `${role.role}【${level}(${miss})】` }),
      ]);
    }),
  ]);
  body.replaceChildren(fieldset);
  if (!dialog.open) dialog.showModal();
  body.querySelector("input")?.focus();
}
async function saveRoleDialog(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const save = $("#role-dialog-save");
  const err = $("#role-dialog-error");
  const current = Array.isArray(state.card?.header?.roles) ? state.card.header.roles : [];
  const roles = {};
  form.querySelectorAll('input[type="checkbox"]').forEach((box) => {
    if (!box.checked) {
      roles[box.name] = "";
      return;
    }
    const existing = current.find((role) => role.role === box.name);
    const raw = String(existing?.raw || "").trim();
    roles[box.name] = (!raw || raw === "有") ? ROLE_PRESENT : raw;
  });
  if (save) { save.disabled = true; save.textContent = "儲存中…"; }
  try {
    const result = await api("/api/profile/role-levels", { method: "POST", body: JSON.stringify({ roles }) });
    state.card = result.healthcard || state.card;
    state.quotes = result.quote || state.quotes;
    applyRoleAmounts(result);
    if (result.history) state.history = result.history;
    renderCard(); renderValue(); renderEdit();
    $("#role-dialog")?.close();
    toast("已儲存，已依最新資料重新計算", "ok");
  } catch (e) {
    if (err) { err.hidden = false; err.textContent = e.detail || "儲存失敗，請稍後再試。"; }
  } finally {
    if (save) { save.disabled = false; save.textContent = "儲存"; }
  }
}
function openMemberDialog() {
  const dialog = $("#member-dialog");
  const status = $("#member-dialog-status");
  const join = $("#member-dialog-join");
  const err = $("#member-dialog-error");
  if (!dialog || !status || !join) return;
  if (err) { err.hidden = true; err.textContent = ""; }
  const member = !!state.card?.header?.member_ok;
  const until = String(state.card?.header?.member_until || "").trim();
  status.textContent = member
    ? (until ? `您已是 CARES 會員，有效至 ${until}。` : "您已是 CARES 會員。")
    : "加入後，卡片會亮起綠色的「CARES會員」。";
  join.hidden = member;
  if (!dialog.open) dialog.showModal();
  (member ? $("#member-dialog-cancel") : join)?.focus();
}
async function joinMember() {
  const join = $("#member-dialog-join");
  const err = $("#member-dialog-error");
  if (join) { join.disabled = true; join.textContent = "加入中…"; }
  try {
    const result = await api("/api/card-identity", { method: "PUT", body: JSON.stringify({ join_member: true }) });
    state.card = result.healthcard || state.card;
    renderCard(); renderValue();
    $("#member-dialog")?.close();
    toast("已加入 CARES 會員", "ok");
  } catch (e) {
    if (err) { err.hidden = false; err.textContent = e.detail || "加入失敗，請稍後再試。"; }
  } finally {
    if (join) { join.disabled = false; join.textContent = "加入 CARES 會員"; }
  }
}
function initCardDialogs() {
  $("#role-dialog-form")?.addEventListener("submit", saveRoleDialog);
  $("#role-dialog-cancel")?.addEventListener("click", () => $("#role-dialog")?.close());
  $("#member-dialog-cancel")?.addEventListener("click", () => $("#member-dialog")?.close());
  $("#member-dialog-join")?.addEventListener("click", joinMember);
  $("#photo-dialog-file")?.addEventListener("change", async (event) => {
    const picked = event.currentTarget.files && event.currentTarget.files[0];
    event.currentTarget.value = "";
    if (picked) await uploadPhotoFile(picked);
  });
  $("#photo-dialog-delete")?.addEventListener("click", deletePhoto);
  $("#photo-dialog-close")?.addEventListener("click", () => {
    if (photoDialogState.askingDelete) {
      setPhotoDeleteAsk(false);
      $("#photo-dialog-delete")?.focus();
      return;
    }
    $("#photo-dialog")?.close();
  });
  $("#photo-dialog")?.addEventListener("close", () => {
    revokePhotoPreview();
    setPhotoDeleteAsk(false);
  });
}
function initFieldDialog() {
  const dialog = $("#field-dialog");
  const form = $("#field-dialog-form");
  if (!dialog || !form) return;
  form.addEventListener("submit", saveFieldDialog);
  $("#field-dialog-cancel")?.addEventListener("click", () => {
    if (fieldDialogState.askingLeave) {
      setDialogLeave(false);
      (dialogControl() || $("#case-editor-add"))?.focus();
      return;
    }
    requestCloseFieldDialog();
  });
  dialog.addEventListener("cancel", (e) => {
    e.preventDefault();
    requestCloseFieldDialog();
  });
}


// ---------- B 編輯資料 ----------
// 欄位設定：白話標籤、範例、輸入型態、驗證
const FIELD_META = {
  "姓名": { label: "姓名", type: "text", hint: "您的真實姓名。例如：王小美", required: true },
  "生日": { label: "生日", type: "date", hint: "例如：1985-05-20" },
  "手機": { label: "手機", type: "tel", inputmode: "numeric", pattern: "09\\d{8}", hint: "例如：0912345678（10 碼）" },
  "連絡電話": { label: "其他聯絡電話", type: "tel", inputmode: "tel", hint: "市話或備用電話，沒有可留空。例如：04-12345678" },
  "Email": { label: "電子信箱", type: "email", hint: "例如：abc@gmail.com，沒有可留空" },
  "居住地址": { label: "居住地區", type: "text", hint: "方便安排就近案件。例如：台中市西屯區" },
  "服務起始年": { label: "開始服務年份", type: "text", inputmode: "numeric", pattern: "(19|20)\\d{2}", readonly: true },
  "是否有保母證": { label: "是否有保母證", type: "select", options: ["", "有", "沒有"], hint: "有保母技術士證請選「有」", honest: true },
  "是否有良民證": { label: "是否有良民證", type: "select", options: ["", "有", "沒有"], hint: "警察局開立的良民證" },
  "受訓單位名稱": { label: "上過課的單位", type: "textarea", hint: "例如：YesMa全球華人月嫂培訓中心、OO月子餐研習", honest: true },
  "相關證照名稱": { label: "證書", type: "photo", hint: "請上傳證書照片，系統會自動讀出文字" },
  "可4小時": { label: "4 小時", type: "chip" },
  "可9小時": { label: "9 小時", type: "chip" },
  "可24小時": { label: "24 小時", type: "chip" },
  "自訂接案日期": { label: "平台外接案", type: "textarea", hint: "請填寫您在本平台以外的接案區間。格式：2025/01/01~2025/03/31，多筆請換行。若沒有可留空。", honest: true },
};
const SECTIONS = [
  { title: "基本資料", fields: ["姓名", "生日", "手機", "連絡電話", "Email", "居住地區又名居住地址"] },
];

function renderEdit() {
  const root = $("#edit-root"); if (!root) return; root.replaceChildren();
  const p = state.profile; if (!p) return;

  root.append(el("div", { class: "edit-intro", html:
    "請照實填寫。資料寫正確、寫完整後，按最下面的<strong>「儲存並重算」</strong>，就會回到個人加值看到最新金額。" }));

  // 完整度進度
  const bar = el("div", { class: "progressbar" }, [el("i")]);
  root.append(el("div", { class: "card" }, [
    el("div", { style: "display:flex;justify-content:space-between;margin-bottom:.4rem;font-weight:700" }, [
      el("span", { text: "填寫完整度" }), el("span", { id: "edit-progress-pct", text: "0%" }),
    ]), bar,
  ]));

  const form = el("form", { id: "edit-form", novalidate: true });

  // 基本資料
  form.append(sectionCard("基本資料", ["姓名", "生日", "手機", "連絡電話", "Email", "居住地址"], p));
  form.append(sectionCard("年資與證照", ["服務起始年", "是否有保母證", "是否有良民證", "受訓單位名稱"], p));
  form.append(certCard());
  // 可服務時段
  form.append(timeChipsCard(p));
  // 接案日期（進階）
  form.append(caseDatesCard(p));
  // 唯讀：滿意度與解約
  form.append(lockedCard());

  root.append(form);

  const status = $("#save-status");
  if (status) status.textContent = "改好後按右邊儲存";
  syncSaveBar("tab-value");

  form.addEventListener("input", updateEditProgress);
  form.addEventListener("submit", onSaveProfile);
  updateEditProgress();
  initUserInvalidFallback(form);
}

function fieldNode(name, p, idPrefix = "f_") {
  const m = FIELD_META[name]; if (!m || m.type === "photo") return null;
  const val = (p.fields[name] ?? "");
  const id = idPrefix + name;
  const errId = id + "_err";
  const labelKids = [m.label];
  if (m.required) labelKids.push(el("span", { class: "req", text: " ＊" }));
  if (m.honest) labelKids.push(el("span", { class: "honest-tag", text: "請照實填寫" }));
  const label = el("label", { for: id }, labelKids);
  const hint = m.hint ? el("span", { class: "hint", id: id + "_hint", text: m.hint }) : null;

  let control;
  const common = { id, name, "aria-describedby": (hint ? id + "_hint " : "") , "data-error": errId };
  if (m.type === "select") {
    control = el("select", common, m.options.map((o) =>
      el("option", { value: o, ...(o === val ? { selected: true } : {}) }, [o || "（請選擇）"])));
  } else if (m.type === "textarea") {
    control = el("textarea", { ...common, rows: idPrefix === "d_" ? 6 : 3 }, [val]);
  } else {
    const attrs = { ...common, type: m.type === "date" ? "date" : (m.type === "tel" ? "tel" : (m.type === "email" ? "email" : "text")), value: m.type === "date" ? toDateInput(val) : val };
    if (m.inputmode) attrs.inputmode = m.inputmode;
    if (m.pattern) attrs.pattern = m.pattern;
    if (m.required) attrs.required = true;
    attrs.enterkeyhint = "next";
    if (m.type !== "date") { attrs.autocomplete = name === "Email" ? "email" : (m.type === "tel" ? "tel" : "off"); }
    control = el("input", attrs);
  }
  const err = el("span", { class: "error-msg", id: errId }, [
    el("span", { role: "img", "aria-label": "錯誤", text: "❌ " }), m.pattern || m.type === "email" ? "格式好像不太對，請照上面的範例填寫。" : "這個欄位的內容有誤。",
  ]);
  const empty = !String(m.type === "date" ? toDateInput(val) : val).trim();
  const status = fillStatus(name, !empty);
  const gapText = status === "empty" ? "目前還沒有這筆資料" : (status === "incomplete" ? "資料還不完整" : "");
  const gap = gapText ? el("span", { class: "field-gap", text: gapText }) : null;
  return el("div", { class: "field" + (gapText ? " field--gap" : "") }, [label, hint, control, gap, err]);
}
function sectionCard(title, names, p) {
  return el("div", { class: "card" }, [el("h2", { text: title }), ...names.map((n) => n === "服務起始年" ? startYearPanel("f_") : fieldNode(n, p)).filter(Boolean)]);
}
function timeChipsCard(p) {
  const names = ["可4小時", "可9小時", "可24小時"];
  const chips = el("div", { class: "chips" }, names.map((n) => {
    const on = !!String(p.fields[n] || "").trim();
    const b = el("button", { type: "button", class: "chip", id: "f_" + n, "aria-pressed": on ? "true" : "false", "data-field": n }, [FIELD_META[n].label]);
    b.addEventListener("click", () => { const now = b.getAttribute("aria-pressed") === "true"; b.setAttribute("aria-pressed", now ? "false" : "true"); });
    return b;
  }));
  const hoursStatus = fillStatus("可服務時段", names.some((n) => String(p.fields[n] || "").trim()));
  return el("div", { class: "card" + (hoursStatus === "empty" ? " field--gap" : "") }, [
    el("h2", { text: "我可以服務的時段" }),
    el("p", { class: "hint", text: "可以接的時段請點亮（可多選）" }),
    chips,
    hoursStatus === "empty" ? el("p", { class: "field-gap", text: "目前還沒有這筆資料" }) : null,
  ]);
}
function caseDatesCard(p) {
  const platform = platformCaseText();
  return el("div", { class: "card" }, [
    el("h2", { text: "接案區間" }),
    el("fieldset", { class: "case-split" }, [
      el("legend", { text: "平台外接案" }),
      el("p", { class: "value-status__stat", text: caseStatsText(fieldText("自訂接案日期")) }),
      el("p", { class: "hint", text: "只有這一部分可以自己填寫。" }),
      fieldNode("自訂接案日期", p),
    ]),
    el("fieldset", { class: "case-split case-split--locked" }, [
      el("legend", { text: "平台上接案" }),
      el("p", { class: "value-status__note", text: "資料來源由{月嫂資料/客服接案日期}統計" }),
      el("p", { class: "value-status__stat", text: roleCaseStatsText() }),
      el("p", { class: "hint", text: "由平台記錄，不能自己改。" }),
      el("div", { class: "readonly-box readonly-box--block" }, [
        el("span", { text: "🔒" }),
        platform ? caseListNode(platform, "oncases", "case-list") : el("span", { text: "尚無平台資料" }),
      ]),
    ]),
  ]);
}
function lockedCard() {
  const row = (title, note) => el("div", { class: "field field--locked" }, [
    el("label", {}, [title, el("span", { class: "honest-tag", text: "系統維護" })]),
    el("div", { class: "readonly-box" }, [el("span", { text: "🔒" }), el("span", { text: note })]),
  ]);
  return el("div", { class: "card" }, [
    el("h2", { text: "由系統維護的項目（無法編輯）" }),
    el("div", { class: "field field--locked" }, [
      el("label", {}, ["平台上接案", el("span", { class: "honest-tag", text: "系統維護" })]),
      el("p", { class: "value-status__note", text: "資料來源由{月嫂資料/客服接案日期}統計" }),
      el("p", { class: "value-status__stat", text: roleCaseStatsText() }),
      el("div", { class: "readonly-box readonly-box--block" }, [
        el("span", { text: "🔒" }),
        platformCaseText()
          ? caseListNode(platformCaseText(), "oncases", "case-list")
          : el("span", { text: "尚無平台資料。由平台記錄，無法自行修改。" }),
      ]),
    ]),
    el("div", { class: "field field--locked" }, [
      el("label", {}, ["客戶平均滿意度", el("span", { class: "honest-tag", text: "系統維護" })]),
      el("p", { class: "value-status__note", text: satisfactionNote() }),
      el("div", { class: "readonly-box readonly-box--block" }, [
        el("span", { text: "🔒" }),
        el("span", { text: satisfactionText() || "尚無平台資料。由平台記錄，無法自行修改。" }),
      ]),
    ]),
    el("div", { class: "field field--locked" }, [
      el("label", {}, ["因服務者緣故解約率", el("span", { class: "honest-tag", text: "系統維護" })]),
      el("p", { class: "value-status__note", text: terminationNote() }),
      el("div", { class: "readonly-box readonly-box--block" + (terminationCount() ? " readonly-box--bad" : " readonly-box--ok") }, [
        el("span", { text: "🔒" }),
        terminationCount()
          ? el("div", {}, [
            el("ul", { class: "value-status__reasons" }, terminationReasons().map((reason) => el("li", { text: reason }))),
            el("p", { class: "value-status__summary", text: terminationSummary() || `${terminationCount()}筆 | ${terminationDates().join("、")}` }),
          ])
          : el("span", { text: "無解約紀錄" }),
      ]),
    ]),
    el("p", { class: "lock-note", text: "這些項目由平台記錄，不能自己改。" }),
  ]);
}

function collectFields() {
  const form = $("#edit-form"); const out = {};
  for (const ctl of form.querySelectorAll("input[name], select[name], textarea[name]")) {
    if (ctl.type === "file") continue;
    if (ctl.name === "服務起始年") continue;
    const raw = ctl.value.trim();
    out[ctl.name] = ctl.type === "date" ? fromDateInput(raw) : raw;
  }
  for (const chip of form.querySelectorAll(".chip[data-field]")) out[chip.dataset.field] = chip.getAttribute("aria-pressed") === "true" ? "可" : "";
  if (startYearState.recognized && startYearState.year) out["服務起始年"] = startYearState.year;
  return out;
}
function updateEditProgress() {
  const fields = collectFields();
  const names = Object.keys(FIELD_META).filter((n) => n !== "相關證照名稱");
  const filled = names.filter((n) => String(fields[n] || "").trim()).length
    + ((certItems().length || fieldText("相關證照名稱")) ? 1 : 0);
  const pct = Math.round(filled / (names.length + 1) * 100);
  const bar = $("#edit-root .progressbar > i"); if (bar) bar.style.width = pct + "%";
  const lab = $("#edit-progress-pct"); if (lab) lab.textContent = pct + "%";
}

async function onSaveProfile(e) {
  e.preventDefault();
  const form = e.currentTarget;
  if (!form.checkValidity()) { form.reportValidity(); toast("有欄位格式不正確，請看紅色提示。", "err"); return; }
  const status = $("#save-status"); const btn = $("#save-btn");
  if (btn) { btn.disabled = true; }
  const old = btn ? btn.textContent : "儲存並重算";
  if (btn) btn.textContent = "儲存中…";
  if (status) status.textContent = "儲存並重新計算中…";
  try {
    const r = await api("/api/profile", { method: "PUT", body: JSON.stringify({ fields: collectFields() }) });
    state.card = r.healthcard || state.card;
    state.quotes = r.quote || state.quotes;
    applyRoleAmounts(r);
    if (r.history) state.history = r.history;
    else {
      const quote = await api("/api/quote").catch(() => null);
      if (quote) {
        state.quotes = quote.quotes || state.quotes;
        applyRoleAmounts(quote);
        state.history = quote.history || state.history;
      }
    }
    const profile = await api("/api/profile").catch(() => null);
    if (profile) state.profile = profile;
    renderCard(); renderValue(); renderEdit();
    toast("已儲存，已依最新資料重新計算", "ok");
    if (status) status.textContent = "已儲存 ✓";
    selectTab("tab-value");
  } catch (err) { toast(err.detail || "儲存失敗，請稍後再試。", "err"); if (status) status.textContent = "儲存失敗"; }
  finally { if (btn) { btn.disabled = false; btn.textContent = old; } }
}

// :user-invalid 後備（舊瀏覽器）＋ aria 同步（精簡版）
function initUserInvalidFallback(form) {
  if (CSS.supports && CSS.supports("selector(:user-invalid)")) return;
  const sync = (input) => {
    if (!input.matches || !input.matches("input, select, textarea")) return;
    const ok = input.validity.valid;
    input.classList.toggle("user-invalid-fallback", !ok);
    input.setAttribute("aria-invalid", ok ? "false" : "true");
  };
  form.addEventListener("blur", (e) => sync(e.target), true);
  form.addEventListener("input", (e) => sync(e.target));
}

// ---------- 載入 ----------
async function loadCard() { state.card = await api("/api/healthcard?demand=月嫂"); }
function initTestLogin() {
  const btn = document.getElementById("test-login-btn");
  if (!btn) return;
  btn.addEventListener("click", async () => {
    const payload = {
      line_user_id: (document.getElementById("test-user-id")?.value || "").trim(),
      display_name: (document.getElementById("test-display-name")?.value || "").trim(),
    };
    const original = btn.textContent;
    btn.disabled = true; btn.textContent = "測試登入中…";
    try {
      // 帶入輸入欄的 userId / 顯示名稱；空值則由後端用設定的 mock 月嫂。
      const r = await api("/auth/test-login", { method: "POST", body: JSON.stringify(payload) });
      if (r && r.bound) { location.href = "/app"; return; }
      toast("此 userId 已在 chats 登記，但尚未綁定月嫂資料");
    } catch (e) {
      toast(e.detail || "測試登入失敗");
    }
    btn.disabled = false; btn.textContent = original;
  });
}

// ---------- 登入頁：未登入留在此頁，已登入導向主應用頁 ----------
async function bootLogin() {
  showLoginError();
  initTestLogin();
  try {
    await api("/api/me");        // 已登入 → 進主應用頁
    location.replace("/app");
  } catch (e) { /* 未登入或錯誤 → 留在登入頁 */ }
}

// ---------- 主應用頁：未登入導回登入頁，已登入渲染 ----------
async function bootApp() {
  await ensureTemporal();
  initTabs();
  initFieldDialog();
  initCaseDialogs();
  initContractReplaceDialog();
  initCertInfoDialog();
  initCertAppealDialog();
  initNoticeBell();
  initCardDialogs();
  try {
    state.me = await api("/api/me");
  } catch (e) { location.replace("/"); return; }  // 401 已在 api() 跳轉；其餘也導回登入頁
  $("#user-name").textContent = state.me.name || state.me.line_nickname || "";
  if (state.me.picture_url) $("#user-avatar").src = state.me.picture_url; else $("#user-avatar").hidden = true;
  $("#logout-btn").addEventListener("click", async () => { await api("/auth/logout", { method: "POST" }).catch(() => {}); location.href = "/"; });

  const [card, quote, profile] = await Promise.all([
    api("/api/healthcard?demand=月嫂").catch(() => null),
    api("/api/quote").catch(() => ({ quotes: [], history: {} })),
    api("/api/profile").catch(() => null),
  ]);
  state.card = card; state.quotes = (quote && quote.quotes) || []; applyRoleAmounts(quote); state.history = (quote && quote.history) || {}; state.profile = profile;
  renderCard(); renderValue(); renderEdit(); renderNoticeBell();
  selectTab("tab-value");
}

// ---------- 依目前頁面決定啟動流程 ----------
function boot() {
  if (document.getElementById("login-screen")) return bootLogin();
  if (document.getElementById("app-screen")) return bootApp();
}

boot();
