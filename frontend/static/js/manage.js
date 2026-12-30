"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const el = (tag, props = {}, kids = []) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined && v !== false) n.setAttribute(k, v === true ? "" : v);
  }
  for (const c of [].concat(kids)) if (c != null) n.append(c);
  return n;
};
const api = async (path, opts = {}) => {
  const res = await fetch(path, { credentials: "same-origin", headers: { "Content-Type": "application/json" }, ...opts });
  if (res.status === 401) { location.replace("/"); throw new Error("unauthorized"); }
  if (!res.ok) {
    let detail = "";
    try { detail = (await res.json()).detail || ""; } catch (e) { /* ignore */ }
    throw new Error(detail || `${res.status}`);
  }
  return res.json();
};
let toastTimer;
const toast = (msg, kind = "") => {
  const t = $("#toast"); t.textContent = msg; t.className = "toast" + (kind ? " toast--" + kind : ""); t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => (t.hidden = true), 3200);
};

function certLine(cert) {
  if (!cert) return "找不到這張證書";
  const top = [cert["受證人"] || "未讀出", cert["主名稱與級別"] || cert["主名稱"] || "證書"].join("　");
  const bot = [cert["發證單位"] || "未讀出", cert["發證日期"] || "未讀出"].join("　");
  return top + "\n" + bot;
}

async function render() {
  const root = $("#manage-root");
  const data = await api("/api/manage/appeals");
  const rows = (data.cert_board || []).filter((row) => row.id !== "unsorted");
  root.replaceChildren();
  if (!(data.appeals || []).length) {
    root.append(el("p", { class: "cert-empty", text: "目前沒有待審申請" }));
    return;
  }
  data.appeals.forEach((item) => {
    const cert = item.cert || {};
    const pick = el("select", { class: "manage-pick" });
    rows.forEach((row) => pick.append(el("option", { value: row.id, text: `${row.level}　${row.name}` })));
    const go = el("button", { type: "button", class: "cert-upload", text: "改到這類" });
    go.addEventListener("click", async () => {
      go.disabled = true;
      try {
        await api("/api/manage/appeals/" + encodeURIComponent(item.id), {
          method: "POST",
          body: JSON.stringify({ category: pick.value }),
        });
        toast("已改好，並通知申請人", "ok");
        await render();
      } catch (e) {
        toast(e.message || "還沒改成功", "err");
        go.disabled = false;
      }
    });
    root.append(el("article", { class: "manage-item" }, [
      el("p", { class: "manage-name", text: item.name || "申請人" }),
      el("p", { class: "cert-line__top", text: certLine(cert).split("\n")[0] }),
      el("p", { class: "cert-line__bot", text: certLine(cert).split("\n")[1] || "" }),
      el("p", { class: "manage-from", text: "目前在：" + (cert["類別名稱"] || "還沒對上類別") }),
      pick,
      go,
    ]));
  });
}

render().catch((e) => {
  $("#manage-root").replaceChildren(el("p", { class: "cert-empty", text: e.message || "載入失敗" }));
});
