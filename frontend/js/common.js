/* 色牢度染厂台 · 公共 */
window.DF = {
  LABELS: {
    id: "编号", lot_no: "坯布批号", fabric: "织物", gsm: "克重", status: "状态", note: "备注",
    recipe_no: "配方号", dye_code: "染料代号", run_no: "开车号", speed_mpm: "车速",
    test_no: "检测号", grade: "等级", dry_grade: "干摩", wet_grade: "湿摩", hours: "日晒小时",
    grade_no: "判级号", de_cmc: "ΔE", rank: "色差档", card_no: "色卡号",
    created_at: "创建", updated_at: "更新", actor: "操作人",
  },
  STATUS_CLASS: {
    "已点收": "st-ok", "待点收": "st-warn", "定方": "st-ok", "试配": "st-warn",
    "已落布": "st-ok", "轧染中": "st-warn", "待开": "st-warn",
    "达标": "st-ok", "未测": "st-warn", "未达标": "st-bad",
    "已判": "st-ok", "待判": "st-warn", "A级": "st-ok", "B级": "st-warn", "退染": "st-bad", "待定": "st-warn",
    "已封样": "st-ok", "草稿色卡": "st-warn", "作废": "st-bad",
  },
  NAV: [
    { href: "/cloths", key: "cloths", label: "坯布入厂" },
    { href: "/recipes", key: "recipes", label: "染液配方" },
    { href: "/pads", key: "pads", label: "轧染开车" },
    { href: "/washes", key: "washes", label: "皂洗牢度" },
    { href: "/rubs", key: "rubs", label: "摩擦牢度" },
    { href: "/lights", key: "lights", label: "日晒牢度" },
    { href: "/grades", key: "grades", label: "色差判级" },
    { href: "/cards", key: "cards", label: "出厂色卡" },
  ],
  esc(v) {
    return String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;" }[c]));
  },
  async api(method, url, body) {
    const opt = { method, headers: { "Content-Type": "application/json" }, credentials: "same-origin" };
    if (body !== undefined) opt.body = JSON.stringify(body);
    const res = await fetch(url, opt);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || data.message || res.statusText);
    return data;
  },
  flash(msg, bad) {
    const bar = document.getElementById("flash-bar");
    if (!bar) return;
    bar.textContent = msg;
    bar.classList.remove("hidden");
    bar.style.borderColor = bad ? "var(--bad)" : "var(--ok)";
  },
  renderNav(active) {
    const host = document.getElementById("loom-rail");
    if (!host) return;
    host.innerHTML = `<span class="brand">色牢度染厂台</span>` +
      this.NAV.map((n) => `<a class="${n.key===active?"active":""}" href="${n.href}">${this.esc(n.label)}</a>`).join("") +
      `<a href="#" id="btn-logout">退出</a>`;
    document.getElementById("btn-logout")?.addEventListener("click", async (e) => {
      e.preventDefault();
      await this.api("POST", "/api/logout", {});
      location.href = "/login";
    });
  },
  async loadSession(active) {
    this.renderNav(active);
    const banner = document.getElementById("session-banner");
    try {
      const s = await this.api("GET", "/api/session");
      if (!s.ok) { location.href = "/login"; return null; }
      if (banner) banner.textContent = `${s.user.label}（${s.user.username}）· ${s.can_write ? "可写" : "只读"}`;
      if (!s.can_write) {
        document.querySelectorAll("[data-write-only]").forEach((el) => {
          el.disabled = true;
          if (el.tagName === "FORM") el.querySelectorAll("input,button").forEach((x) => { x.disabled = true; });
        });
      }
      return s;
    } catch (ex) {
      if (banner) banner.textContent = String(ex.message || ex);
      location.href = "/login";
      return null;
    }
  },
  renderTable(host, items, keys) {
    if (!host) return;
    if (!items?.length) { host.innerHTML = "<p class='muted'>暂无数据</p>"; return; }
    const ks = keys?.length ? keys : Object.keys(items[0]);
    const head = ks.map((k) => `<th>${this.esc(this.LABELS[k]||k)}</th>`).join("");
    const body = items.map((row) => `<tr>${ks.map((k) => {
      const v = row[k];
      if (k === "status" || k === "rank") return `<td><span class="${this.STATUS_CLASS[v]||""}">${this.esc(v)}</span></td>`;
      return `<td>${this.esc(v)}</td>`;
    }).join("")}</tr>`).join("");
    host.innerHTML = `<table class="data"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
  },
  statusTone(st) {
    return this.STATUS_CLASS[st] || "";
  },
  renderBlockers(list) {
    if (!list?.length) return "<span class='st-ok'>无阻断</span>";
    return list.map((x) => `<li>${this.esc(x)}</li>`).join("");
  },
  async loadTriageHint(hostId) {
    const host = document.getElementById(hostId);
    if (!host) return;
    try {
      const data = await this.api("GET", "/api/dye/triage");
      const items = (data.items || []).slice(0, 5);
      if (!items.length) {
        host.innerHTML = "<p class='muted'>当前无染程阻断批</p>";
        return;
      }
      host.innerHTML = "<ul>" + items.map((it) =>
        `<li><strong>${this.esc(it.lot_no)}</strong> · ${it.blocker_count} 项阻断 · ${(it.top||[]).map((t)=>this.esc(t)).join("；")}</li>`
      ).join("") + "</ul>";
    } catch (ex) {
      host.innerHTML = `<p class='muted'>${this.esc(ex.message || ex)}</p>`;
    }
  },
  bindPage(cfg) {
    const run = async () => {
      await this.loadSession(cfg.active);
      const refresh = async () => {
        try {
          const data = await this.api("GET", cfg.apiBase);
          this.renderTable(document.getElementById("data-table"), data.items || [], cfg.preferredKeys);
          const box = document.getElementById("summary-box");
          if (box) box.textContent = JSON.stringify({ summary: data.summary, page: data.page }, null, 2);
          await this.loadTriageHint("triage-hint");
        } catch (ex) { this.flash(String(ex.message || ex), true); }
      };
      document.getElementById("btn-refresh")?.addEventListener("click", refresh);
      document.getElementById("btn-cross")?.addEventListener("click", async () => {
        const lot = document.getElementById("cross-lot")?.value?.trim();
        if (!lot) { this.flash("请填写坯布批号", true); return; }
        try {
          const data = await this.api("GET", `/api/lot/${encodeURIComponent(lot)}/cross`);
          const report = await this.api("GET", `/api/dye/report/${encodeURIComponent(lot)}`);
          const out = document.getElementById("cross-out");
          if (out) out.textContent = JSON.stringify({ cross: data, report }, null, 2);
        } catch (ex) { this.flash(String(ex.message || ex), true); }
      });
      document.getElementById("action-form")?.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const body = {};
        for (const [k, v] of fd.entries()) body[k] = (cfg.formMap && cfg.formMap[k]) ? cfg.formMap[k](v) : v;
        try {
          await this.api("POST", cfg.apiBase, body);
          this.flash("写入成功", false);
          e.target.reset();
          await refresh();
        } catch (ex) { this.flash(String(ex.message || ex), true); }
      });
      await refresh();
    };
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", run);
    else run();
  },
};
