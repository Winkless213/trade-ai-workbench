/* TradeFlow 11.6 全局角色权限隔离 AI 外贸助手抽屉 */
window.AiCopilot = (() => {
  const esc = s => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  let open = false;
  let busy = false;
  let streamSeq = 0;
  let boundUserId = "";
  let messages = [];
  let aiStatus = null;
  let hostCtx = null;

  const isDemoEngine = () => !!window.AiDemoStudio?.shouldUseDemo(aiStatus, hostCtx?.session?.user?.tenant_id);

  function formatLiteMd(text) {
    const safe = esc(text);
    return safe
      .replace(/(^|\n)&gt;\s?(.*)/g, '$1<span class="ai-quote-line">$2</span>')
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/\n/g, "<br/>");
  }

  function rolePrompts(role, ctx) {
    const isDemo = ctx?.session?.user?.tenant_id === "ten-default";
    const proc = window.TF_ROLES?.isProc(role) || role === "procurement" || role === "procurement_manager";
    if (proc) {
      return [
        ...(isDemo ? [{
          text: tr("查保温杯客户售价与毛利", "Check Spain Flask price & margin"),
          hot: true,
          tag: tr("权限拦截", "Guard"),
        }] : []),
        { text: tr("评估球阀厂报价与还价", "Valve quote counter-offer") },
        { text: tr("核查在途 3D 装载率", "Check 3D load utilization") },
        { text: tr("查看公海待认领询盘", "Unclaimed pool inquiries") },
        ...(!isDemo ? [{ text: tr("梳理今日验货计划", "Today's QC schedule") }] : []),
      ];
    }
    const activeOrd = (ctx?.orders || []).find(o => o.case_id === ctx?.activeCaseId);
    const activeName = activeOrd ? tr(activeOrd.title, activeOrd.title_en || activeOrd.title) : "";
    const shortName = activeName.length > 8 ? `${activeName.slice(0, 8)}…` : activeName;
    return [
      { text: tr("汇总在手订单与净利", "Order value & margin") },
      { text: tr("查待核销尾款与锁单", "Pending balance & B/L lock") },
      {
        text: shortName
          ? tr(`起草「${shortName}」催款函`, `Draft balance email for ${shortName}`)
          : tr("起草 70% 尾款催收函", "Draft 70% balance email"),
      },
      { text: tr("评估 3D 改柜省运费", "Evaluate 3D freight savings") },
    ];
  }

  function syncUser(ctx) {
    hostCtx = ctx;
    const uid = ctx?.session?.user?.user_id || "";
    if (uid !== boundUserId) {
      boundUserId = uid;
      streamSeq += 1;
      busy = false;
      messages = [];
      aiStatus = ctx?.adminData?.ai_settings || null;
      if (open) renderDrawer();
    } else if (ctx?.adminData?.ai_settings) {
      aiStatus = ctx.adminData.ai_settings;
    }
    updateTopBtn();
  }

  function updateTopBtn() {
    const btn = document.getElementById("aiCopilotBtn");
    if (!btn) return;
    const isOnline = aiStatus?.engine_mode === "llm" || isDemoEngine();
    btn.innerHTML = `${icon("sparkles", 14)} <span>${tr("AI 助手", "AI Assistant")}</span><span class="ai-status-dot ${isOnline ? "live" : ""}"></span>`;
    btn.title = tr("打开 AI 助手", "Open AI Assistant");
  }

  function ensureDrawerDom() {
    let mask = document.getElementById("aiCopilotMask");
    if (!mask) {
      mask = document.createElement("div");
      mask.id = "aiCopilotMask";
      mask.className = "ai-drawer-mask";
      mask.hidden = true;
      mask.innerHTML = `<aside class="ai-drawer-panel" id="aiCopilotPanel" role="dialog" aria-modal="true"></aside>`;
      document.body.appendChild(mask);
      mask.addEventListener("click", e => { if (e.target === mask) closeDrawer(); });
    }
    return mask;
  }

  function openDrawer(initialPrompt = "") {
    open = true;
    const mask = ensureDrawerDom();
    mask.hidden = false;
    renderDrawer();
    if (initialPrompt && !busy) {
      sendQuestion(initialPrompt);
    } else {
      setTimeout(() => document.getElementById("aiCopilotInput")?.focus(), 80);
    }
  }

  function closeDrawer() {
    open = false;
    const mask = document.getElementById("aiCopilotMask");
    if (mask) mask.hidden = true;
  }

  function toggleDrawer() {
    if (open) closeDrawer(); else openDrawer();
  }

  async function sendQuestion(text) {
    const q = String(text || "").trim();
    if (!q || busy || !hostCtx) return;
    const mySeq = ++streamSeq;
    messages.forEach(m => { if (m.streaming) m.streaming = false; });
    messages.push({ role: "user", content: q });
    busy = true;
    renderDrawer();

    if (isDemoEngine()) {
      await new Promise(r => setTimeout(r, 360));
      if (mySeq !== streamSeq) return;
      const reply = window.AiDemoStudio.buildCopilotReply(q, hostCtx);
      const botMsg = {
        role: "assistant",
        content: "",
        streaming: true,
        engine_mode: reply.engine_mode,
        engine_label: reply.engine_label,
        actions: [],
      };
      messages.push(botMsg);
      busy = false;
      renderDrawer();
      await window.AiDemoStudio.streamText(reply.answer, (partial, done) => {
        if (mySeq !== streamSeq) return;
        botMsg.content = partial;
        const bub = document.getElementById("aiStreamingBubble");
        if (bub) {
          bub.innerHTML = `${formatLiteMd(partial)}${done ? "" : '<span class="ai-stream-caret"></span>'}`;
          const sc = document.getElementById("aiDrawerScroll");
          if (sc) sc.scrollTop = sc.scrollHeight;
        }
        if (done) {
          botMsg.streaming = false;
          botMsg.actions = reply.actions || [];
          renderDrawer();
        }
      }, { delay: 16 });
      return;
    }

    try {
      const history = messages.slice(-8, -1).map(m => ({ role: m.role, content: m.content }));
      const r = await fetch("/api/ai/copilot", {
        method: "POST",
        headers: hostCtx.hdrs(),
        body: JSON.stringify({ question: q, active_case_id: hostCtx.activeCaseId || "", history }),
      });
      if (mySeq !== streamSeq) return;
      const d = await r.json();
      if (!r.ok) {
        messages.push({ role: "assistant", content: d.detail || tr("AI 请求失败", "AI request failed"), engine_label: "Error", actions: [] });
      } else {
        messages.push({
          role: "assistant",
          content: d.answer,
          engine_mode: d.engine_mode,
          engine_label: d.engine_label,
          scope: d.role_scope_note,
          actions: d.suggested_actions || [],
        });
      }
    } catch {
      if (mySeq !== streamSeq) return;
      messages.push({ role: "assistant", content: tr("连接 AI 助手失败，请稍后重试", "Unable to reach AI Assistant"), engine_label: "Offline", actions: [] });
    }
    busy = false;
    renderDrawer();
  }

  function renderDrawer() {
    if (!open || !hostCtx) return;
    ensureDrawerDom();
    const panel = document.getElementById("aiCopilotPanel");
    if (!panel) return;
    const role = hostCtx.role || "sales";
    const isLlm = aiStatus?.engine_mode === "llm";
    const useDemo = isDemoEngine();
    const roleHint = {
      ceo: tr("总经理视角", "Executive"),
      sales_manager: tr("业务主管视角", "Sales Manager"),
      sales: tr("业务员视角", "Sales"),
      procurement_manager: tr("采购隔离视角", "Procurement Isolated"),
      procurement: tr("采购隔离视角", "Procurement Isolated"),
      finance: tr("财务视角", "Finance"),
    }[role] || "";
    const prompts = rolePrompts(role, hostCtx);
    const engineBadge = isLlm
      ? `<span class="badge ok">${tr("在线模型", "Live LLM")}</span>`
      : (useDemo ? `<span class="badge info">${tr("澜途 AI 引擎", "LanTu AI")}</span>` : `<span class="badge neutral">${tr("规则模式", "Rule Mode")}</span>`);

    panel.innerHTML = `
      <div class="ai-drawer-head">
        <div>
          <div style="display:flex;align-items:center;gap:7px">
            <span class="ai-pill-ico">${icon("sparkles", 15)}</span>
            <strong>${tr("AI 助手", "AI Assistant")}</strong>
            ${engineBadge}
          </div>
          ${roleHint ? `<div class="sub-hint" style="margin-top:3px">${esc(roleHint)}</div>` : ""}
        </div>
        <div class="chip-row">
          ${messages.length ? `<button type="button" class="btn sm ghost" id="aiClearChatBtn">${tr("新对话", "Clear")}</button>` : ""}
          <button type="button" class="btn sm ghost" id="aiCloseDrawerBtn">✕</button>
        </div>
      </div>

      <div class="ai-drawer-body" id="aiDrawerScroll">
        ${!messages.length ? `
          <div class="ai-welcome">
            <div class="ai-welcome-title">${tr("选择常见问题或直接输入", "Quick Prompts")}</div>
            <div class="ai-prompt-grid">
              ${prompts.map(p => `<button type="button" class="ai-prompt-btn ${p.hot ? "rbac-hot" : ""}" data-ai-prompt="${esc(p.text)}"><span>${esc(p.text)}</span>${p.tag ? `<span class="badge warn" style="flex-shrink:0">${esc(p.tag)}</span>` : ""}</button>`).join("")}
            </div>
          </div>` : `
          <div class="ai-msg-list">
            ${messages.map(m => `
              <div class="ai-msg ${m.role === "user" ? "user" : "bot"}">
                ${m.role === "assistant" && m.engine_mode === "rbac_guard" ? `<div class="ai-msg-meta"><span class="badge warn">${icon("lock", 11)} ${tr("已按岗位权限拦截", "Access Restricted")}</span></div>` : ""}
                ${m.role === "assistant" && m.engine_mode === "demo_studio" ? `<div class="ai-msg-meta"><span class="badge info" style="font-size:10.5px">${icon("sparkles", 11)} ${esc(m.engine_label || tr("澜途 AI 引擎", "LanTu AI"))}</span></div>` : ""}
                <div class="ai-msg-bubble" ${m.streaming ? 'id="aiStreamingBubble"' : ""}>${formatLiteMd(m.content)}${m.streaming ? '<span class="ai-stream-caret"></span>' : ""}</div>
                ${(m.actions || []).length ? `<div class="chip-row" style="margin-top:6px">${m.actions.map((a, idx) => `<button type="button" class="preset-chip" data-ai-act="${idx}" data-act-cid="${esc(a.case_id || "")}" data-act-stage="${esc(a.stage || "1")}" data-act-nav="${esc(a.nav || "")}">${esc(a.label)} →</button>`).join("")}</div>` : ""}
              </div>`).join("")}
            ${busy ? `<div class="ai-msg bot"><div class="ai-msg-bubble ai-typing">${icon("sparkles", 13)} ${tr("正在检索台账并推理…", "Analyzing ledger…")}</div></div>` : ""}
          </div>`}
      </div>

      <div class="ai-drawer-foot">
        <div class="chip-row" style="margin-bottom:6px">
          ${messages.length ? prompts.slice(0, 2).map(p => `<button type="button" class="preset-chip" data-ai-prompt="${esc(p.text)}" style="font-size:11px">${esc(p.text)}</button>`).join("") : ""}
        </div>
        <div style="display:flex;gap:8px;align-items:flex-end;min-width:0">
          <textarea id="aiCopilotInput" class="textarea-inline" rows="2" style="flex:1;min-width:0;box-sizing:border-box;resize:none" placeholder="${tr("输入单号查询进度，或起草英文客户函电…", "Query order status or draft client correspondence…")}" ${busy ? "disabled" : ""}></textarea>
          <button type="button" class="btn primary" id="aiCopilotSendBtn" style="flex-shrink:0" ${busy ? "disabled" : ""}>${icon("send", 14)}</button>
        </div>
      </div>`;

    document.getElementById("aiCloseDrawerBtn")?.addEventListener("click", closeDrawer);
    document.getElementById("aiClearChatBtn")?.addEventListener("click", () => { streamSeq += 1; busy = false; messages = []; renderDrawer(); });
    document.querySelectorAll("[data-ai-prompt]").forEach(b => b.addEventListener("click", () => sendQuestion(b.dataset.aiPrompt)));
    document.querySelectorAll("[data-ai-act]").forEach(b => b.addEventListener("click", () => {
      const cid = b.dataset.actCid;
      const stg = Number(b.dataset.actStage || 1);
      const nav = b.dataset.actNav;
      closeDrawer();
      if (cid) hostCtx.openOrder(cid, stg);
      else if (nav) hostCtx.goNav(nav);
    }));
    const inp = document.getElementById("aiCopilotInput");
    document.getElementById("aiCopilotSendBtn")?.addEventListener("click", () => sendQuestion(inp?.value || ""));
    inp?.addEventListener("keydown", e => {
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendQuestion(inp.value); }
    });
    const sc = document.getElementById("aiDrawerScroll");
    if (sc) sc.scrollTop = sc.scrollHeight;
  }

  return { syncUser, openDrawer, closeDrawer, toggleDrawer };
})();
