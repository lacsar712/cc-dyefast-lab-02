/* 色牢度染厂台 · pads（轧染开车）
 * df-f02 Form A：齐套灯板与开车动作同读 /api/pads/drive-board ↔ dye_gate；
 * 试配笺灯红、开车被拒后拒因停在 #pad-detail-bar（持久字段 last_reject_reason）。
 */
(function () {
  const $ = (id) => document.getElementById(id);
  let session = null;
  let boardItems = [];
  let lotFilter = "";
  let lastSummary = {};
  let lastFormal = [];

  function esc(v) { return DF.esc(v); }

  function lightBadge(it) {
    const map = {
      go: ["灯绿 · 可开", "light-go"],
      blocked: ["灯红 · 禁开", "light-bad"],
      driving: ["灯黄 · 轧染中", "light-warn"],
      fallen: ["灯蓝 · 已落布", "light-ok"],
    };
    const [txt, cls] = map[it.light] || ["未知灯态", "light-warn"];
    return `<span class="light-badge ${cls}">${txt}</span>`;
  }

  function detailHtml(it) {
    const reason = it.detail_reason || it.block_reason || "";
    const gate = it.gate || {};
    const barTone = it.light === "blocked" ? "bar-bad" : it.light === "driving" ? "bar-warn" : "bar-ok";
    return {
      tone: barTone,
      html: `
        <div class="detail-head">
          <strong>轧染详情条 · ${esc(it.run_no)}</strong>
          <span>${esc(it.lot_no)} ／ 配方 ${esc(it.recipe_no || "—")}（${esc(it.recipe_status || "无配方")}）</span>
          ${lightBadge(it)}
        </div>
        <div class="detail-reason ${reason ? "is-bad" : "is-ok"}">
          ${reason ? "拒因：" + esc(reason) : "闸口无阻断；该笺可执行开车。"}
        </div>
        <div class="detail-meta">笺状态：${esc(it.status)} ｜ 闸码：${esc(gate.code || "—")} ｜
          拒因落条时间：${esc(it.last_reject_at || "—")} ｜ 操作人留痕见审计/切流账册</div>`,
    };
  }

  function showDetail(it) {
    const bar = $("pad-detail-bar");
    if (!bar || !it) return;
    const d = detailHtml(it);
    bar.classList.remove("hidden", "bar-bad", "bar-warn", "bar-ok");
    bar.classList.add(d.tone);
    bar.innerHTML = d.html;
  }

  function renderSummary(board) {
    const sum = board.summary || {};
    const chips = [
      ["可开", sum.go || 0, "light-go"],
      ["阻断禁开", sum.blocked || 0, "light-bad"],
      ["轧染中", sum.driving || 0, "light-warn"],
      ["已落布", sum.fallen || 0, "light-ok"],
    ];
    $("light-summary").innerHTML =
      chips.map(([k, v, c]) => `<span class="chip ${c}">${k} <b>${v}</b></span>`).join("") +
      `<span class="chip">定方正式配方 <b>${(board.formal_recipe_nos || []).length}</b> 个</span>`;
  }

  function renderBoard(board) {
    boardItems = board.items || [];
    lastSummary = board.summary || {};
    lastFormal = board.formal_recipe_nos || [];
    renderSummary(board);
    const host = $("drive-board");
    const kw = lotFilter.trim();
    const items = kw ? boardItems.filter((i) => (i.lot_no || "").includes(kw) || (i.run_no || "").includes(kw) || (i.recipe_no || "").includes(kw)) : boardItems;
    if (!items.length) {
      host.innerHTML = "<p class='muted'>暂无开车笺</p>";
      return;
    }
    const canWrite = !!(session && session.can_write);
    const rows = items.map((it) => {
      let action;
      if (it.status === "待开") {
        action = `<button type="button" class="btn-start" data-start-id="${it.id}" ${canWrite ? "" : "disabled"}>开车</button>`;
      } else {
        action = `<button type="button" class="btn-detail" data-detail-id="${it.id}">状态</button>`;
      }
      return `<tr data-row-id="${it.id}" class="${it.light === "blocked" ? "row-blocked" : ""}">
        <td>${esc(it.run_no)}</td>
        <td>${esc(it.lot_no)}</td>
        <td>${esc(it.recipe_no)}<div class="cell-sub">配方态：${esc(it.recipe_status || "缺失")}${it.in_formal_set ? " · 正式集合" : " · 集合外"}</div></td>
        <td>${lightBadge(it)}</td>
        <td><span class="${DF.STATUS_CLASS[it.status] || ""}">${esc(it.status)}</span></td>
        <td class="reason-cell">${it.block_reason ? esc(it.block_reason) : (it.last_reject_reason ? esc(it.last_reject_reason) : "—")}</td>
        <td class="row-actions">${action}<button type="button" class="btn-detail" data-detail-id="${it.id}">详情</button></td>
      </tr>`;
    }).join("");
    host.innerHTML = `<table class="data board-table"><thead><tr>
      <th>开车号</th><th>坯布批号</th><th>配方号 / 定方态</th><th>齐套灯</th><th>笺状态</th><th>拒因（详情条同源）</th><th>操作</th>
    </tr></thead><tbody>${rows}</tbody></table>`;
  }

  async function loadBoard(selectId) {
    const data = await DF.api("GET", "/api/pads/drive-board");
    const board = data.board || data;
    renderBoard(board);
    const target = (selectId != null && boardItems.find((i) => i.id === selectId)) ||
      boardItems.find((i) => i.run_no === "PAD-04") ||
      boardItems.find((i) => i.light === "blocked") || boardItems[0];
    if (target) showDetail(target);
    return board;
  }

  async function refreshLedgerTable() {
    try {
      const data = await DF.api("GET", "/api/pads");
      DF.renderTable($("data-table"), data.items || [],
        ["id", "run_no", "lot_no", "recipe_no", "speed_mpm", "status", "last_reject_reason", "note"]);
      const box = $("summary-box");
      if (box) box.textContent = JSON.stringify({ summary: data.summary, page: data.page }, null, 2);
    } catch (ex) {
      DF.flash(String(ex.message || ex), true);
    }
    await DF.loadTriageHint("triage-hint");
  }

  async function refreshAll(selectId) {
    await Promise.allSettled([refreshLedgerTable(), loadBoard(selectId)]);
  }

  async function onStart(id, btn) {
    if (btn) btn.disabled = true;
    try {
      const r = await DF.api("POST", `/api/pads/${id}/start`, {});
      DF.flash(`开车成功：${r.item.run_no} 已进入「轧染中」（同批唯一活跃车）`, false);
      await refreshAll(id);
    } catch (ex) {
      DF.flash(`开车被拒：${String(ex.message || ex)}`, true);
      // 拒因已由服务端持久化；刷新灯板并把该笺拒因停到详情条
      await refreshAll(id);
    } finally {
      if (btn) btn.disabled = !(session && session.can_write);
    }
  }

  function wireEvents() {
    $("btn-refresh")?.addEventListener("click", () => refreshAll());
    $("btn-board-refresh")?.addEventListener("click", () => refreshAll());
    $("board-lot-filter")?.addEventListener("input", (e) => {
      lotFilter = e.target.value || "";
      renderBoard({ items: boardItems, summary: lastSummary, formal_recipe_nos: lastFormal });
    });    $("drive-board")?.addEventListener("click", (e) => {
      const startBtn = e.target.closest("[data-start-id]");
      const detailBtn = e.target.closest("[data-detail-id]");
      if (startBtn) { onStart(Number(startBtn.dataset.startId), startBtn); return; }
      if (detailBtn) {
        const it = boardItems.find((x) => x.id === Number(detailBtn.dataset.detailId));
        if (it) showDetail(it);
      }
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
      for (const [k, v] of fd.entries()) body[k] = k === "speed_mpm" ? Number(v) : v;
      try {
        const r = await DF.api("POST", "/api/pads", body);
        DF.flash(`写入成功：${r.item.run_no}`, false);
        e.target.reset();
        await refreshAll(r.item.id);
      } catch (ex) {
        DF.flash(`写入被拒：${String(ex.message || ex)}`, true);
        await refreshAll();
      }
    });
  }

  async function boot() {
    session = await DF.loadSession("pads");
    if (!session) return;
    wireEvents();
    await refreshAll();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
