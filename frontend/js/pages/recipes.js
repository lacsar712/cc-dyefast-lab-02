/* 色牢度染厂台 · recipes（染液配方）
 * df-f02：试配行提供「定方切流」按钮 → POST /api/recipes/{id}/status {status:'定方'}
 * （recipe_svc 写入 flow_cutover recipe_fix 账册，正式集合即时生效，轧染灯随之转绿）。
 */
(function () {
  const $ = (id) => document.getElementById(id);
  let session = null;

  function renderTable(items) {
    const host = $("data-table");
    if (!host) return;
    items = items || [];
    if (!items.length) { host.innerHTML = "<p class='muted'>暂无配方</p>"; return; }
    const canWrite = !!(session && session.can_write);
    const cols = [
      ["id", "编号"], ["recipe_no", "配方号"], ["lot_no", "坯布批号"],
      ["dye_code", "染料代号"], ["status", "状态"], ["note", "备注"], ["created_at", "创建"],
    ];
    const body = items.map((r) => {
      const tds = cols.map(([k]) => {
        const v = r[k];
        if (k === "status") return `<td><span class="${DF.STATUS_CLASS[v] || ""}">${DF.esc(v)}</span></td>`;
        return `<td>${DF.esc(v == null ? "" : v)}</td>`;
      }).join("");
      const action = r.status === "试配"
        ? `<button type="button" class="btn-fix" data-fix-id="${r.id}" data-no="${DF.esc(r.recipe_no)}" ${canWrite ? "" : "disabled"}>定方切流</button>`
        : `<span class="muted">已入正式集合</span>`;
      return `<tr>${tds}<td class="row-actions">${action}</td></tr>`;
    }).join("");
    const head = cols.map(([, label]) => `<th>${label}</th>`).join("") + "<th>定方操作</th>";
    host.innerHTML = `<table class="data"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
  }

  async function refresh() {
    try {
      const data = await DF.api("GET", "/api/recipes");
      renderTable(data.items || []);
      const box = $("summary-box");
      if (box) box.textContent = JSON.stringify({ summary: data.summary, page: data.page }, null, 2);
    } catch (ex) {
      DF.flash(String(ex.message || ex), true);
    }
    await DF.loadTriageHint("triage-hint");
  }

  async function fixRecipe(id, no, btn) {
    if (btn) btn.disabled = true;
    try {
      const r = await DF.api("POST", `/api/recipes/${id}/status`, { status: "定方" });
      DF.flash(`配方 ${no} 已定方切流：写入染程切流账册，进入轧染正式集合`, false);
      await refresh();
    } catch (ex) {
      DF.flash(`定方失败：${String(ex.message || ex)}`, true);
      if (btn) btn.disabled = false;
    }
  }

  function wireEvents() {
    $("btn-refresh")?.addEventListener("click", refresh);
    $("data-table")?.addEventListener("click", (e) => {
      const b = e.target.closest("[data-fix-id]");
      if (b) fixRecipe(Number(b.dataset.fixId), b.dataset.no, b);
    });
    $("btn-cross")?.addEventListener("click", async () => {
      const lot = $("cross-lot")?.value?.trim();
      if (!lot) { DF.flash("请填写坯布批号", true); return; }
      try {
        const data = await DF.api("GET", `/api/lot/${encodeURIComponent(lot)}/cross`);
        const report = await DF.api("GET", `/api/dye/report/${encodeURIComponent(lot)}`);
        const out = $("cross-out");
        if (out) out.textContent = JSON.stringify({ cross: data, report }, null, 2);
      } catch (ex) { DF.flash(String(ex.message || ex), true); }
    });
    $("action-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const body = {};
      for (const [k, v] of fd.entries()) body[k] = v;
      try {
        await DF.api("POST", "/api/recipes", body);
        DF.flash("配方写入成功（新配方默认试配，定方后才可轧染开车）", false);
        e.target.reset();
        await refresh();
      } catch (ex) { DF.flash(String(ex.message || ex), true); }
    });
  }

  async function boot() {
    session = await DF.loadSession("recipes");
    if (!session) return;
    wireEvents();
    await refresh();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
