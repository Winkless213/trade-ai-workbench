/* 环节 3：WhatsApp 回复强制红线审校、业务-采购订单协同留言板与备忘提醒 */
window.Stage3View = (() => {
  let auditSeq = 0;
  let replySeq = 0;
  const esc = s => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const DIM_ZH = { responsiveness: "响应及时度", discovery: "需求挖掘", negotiation: "守价谈判", risk_handling: "合规风控", professionalism: "专业促单" };
  const DIM_EN = { responsiveness: "Responsiveness", discovery: "Discovery", negotiation: "Negotiation", risk_handling: "Risk Handling", professionalism: "Professionalism" };

  function formatMsgHtml(text, maskMode) {
    const re = /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|\+\d[\d\s-]{7,}\d/g;
    let out = "", last = 0, m;
    while ((m = re.exec(text)) !== null) {
      out += esc(text.slice(last, m.index));
      const hit = m[0];
      out += maskMode ? `<span class="pii-masked">${hit.includes("@") ? tr("[邮箱已隐藏]", "[Email Hidden]") : tr("[电话已隐藏]", "[Phone Hidden]")}</span>` : `<span class="pii-mark">${esc(hit)}</span>`;
      last = m.index + hit.length;
    }
    return out + esc(text.slice(last));
  }

  function render(ctx) {
    const { currentOrder: c, uiState, memos } = ctx;
    const s3 = c.stage3_qc || {};
    const f = c.fulfillment || {};
    const fin = window.DashboardView.calcOrderFinancials(c);
    const maskMode = !!uiState.maskPii;
    const adopted = !!uiState.adoptedFix;
    const badFb = (s3.replies || []).find(r => r.verdict === "bad");
    const auditRes = uiState.draftAudit;
    const orderMemos = (memos || []).filter(m => !m.order_id || m.order_id === c.case_id);
    const dynamicFloor = !fin.isolated ? ((window.Deliverables.computeQuotedRows(c)[0]?.unitUsd || 68).toFixed(2)) : null;

    let myIdx = 0;
    const bubbles = (s3.messages || []).map(m => {
      if (!m.from_me) return `<div class="wa-bubble buyer"><div class="wa-meta"><strong>${esc(s3.customer_name)}</strong><span>${esc(tAuto(m.ts))}</span></div><div>${formatMsgHtml(m.text, maskMode)}</div></div>`;
      myIdx += 1;
      const fb = (s3.replies || []).find(r => r.idx === myIdx);
      const isBad = fb && fb.verdict === "bad";
      const txt = (isBad && adopted && fb.reply) ? fb.reply : m.text;
      return `<div class="wa-bubble ${isBad ? (adopted ? "me" : "me flagged") : "me"}"><div class="wa-meta"><strong>${tr("我方业务员", "Sales")}</strong><span>${isBad ? (adopted ? tr("已订正", "Corrected") : tr("风险发言", "Flagged")) : ""} ${esc(tAuto(m.ts))}</span></div><div>${formatMsgHtml(txt, maskMode)}</div></div>`;
    }).join("");

    return `
      <div class="split-7-5">
        <div style="display:grid;gap:14px">
          ${fin.isolated ? `
            <div class="panel-card">
              <div class="callout info">${icon("lock", 14)} ${tr("客户会话仅业务员可见，请使用下方内部留言协同", "Client chat is restricted to Sales. Use Internal Notes below.")}</div>
            </div>` : `
            <div class="panel-card">
              <div class="card-head">
                <div>
                  <h3>${tr("客户沟通", "Client Chat")}</h3>
                  <div class="sub-hint">${esc(s3.customer_name)} · ${tr("参考底价", "Floor")} ${fin.currency} ${dynamicFloor}</div>
                </div>
                <button class="btn sm ${maskMode ? "primary" : "ghost"}" id="toggleMaskBtn">${icon("lock", 13)} ${maskMode ? tr("显示联系方式", "Show Contacts") : tr("隐藏联系方式", "Hide Contacts")}</button>
              </div>

              <div class="wa-thread">${bubbles}</div>

              <div class="subtle-box" style="display:grid;gap:8px">
                <div class="ai-assist-bar">
                  <div class="card-head">
                    <strong style="font-size:12.5px;display:inline-flex;align-items:center;gap:5px">${icon("sparkles", 14)} ${tr("AI 起草英文回复", "AI Reply Draft")}</strong>
                  </div>
                  <div class="chip-row">
                    ${[
                      ["hold_price", tr("维持原报价", "Hold Price")],
                      ["chase_deposit", tr("催收定金", "Chase Deposit")],
                      ["chase_balance", tr("催收尾款", "Chase Balance")],
                      ["shipment_update", tr("同步船期", "Shipment Update")],
                    ].map(([ik, il]) => `<button type="button" class="preset-chip" data-ai-reply-intent="${ik}" ${uiState.aiReplyLoading ? "disabled" : ""}>${esc(il)}</button>`).join("")}
                  </div>
                  <div style="display:flex;gap:6px">
                    <input id="aiReplyHintInp" class="input-inline" style="flex:1;font-size:12px" value="${esc(uiState.aiReplyHint || "")}" placeholder="${tr("补充一句要求，如：提醒下周二截关、附 CE 认证…", "Add a note, e.g. Tuesday cutoff or CE cert…")}" />
                    <button type="button" class="btn sm primary" id="aiReplyCustomBtn" ${uiState.aiReplyLoading ? "disabled" : ""}>${uiState.aiReplyLoading ? tr("起草中…", "Drafting…") : tr("生成草稿", "Draft")}</button>
                  </div>
                  ${uiState.aiReply ? `
                    <div class="subtle-box" style="background:var(--surface);display:grid;gap:5px;font-size:12px">
                      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap">
                        <span class="badge ${uiState.aiReply.redline_passed ? "ok" : "warn"}">${uiState.aiReply.redline_passed ? tr("价格与交期合规", "Safe to Send") : tr("请复核报价或交期", "Review Terms")}</span>
                      </div>
                      ${uiState.aiReply.reply_zh ? `<div><strong>${tr("中文大意", "Summary")}:</strong> ${esc(uiState.aiReply.reply_zh)}</div>` : ""}
                      ${(uiState.aiReply.key_points || []).length ? `<div class="sub-hint">${uiState.aiReply.key_points.map(k => `· ${esc(k)}`).join(" ")}</div>` : ""}
                    </div>` : ""}
                </div>

                <div class="card-head">
                  <strong>${tr("回复草稿", "Reply Draft")}</strong>
                  ${ctx.session?.user?.tenant_id === "ten-default" ? `
                    <div class="chip-row">
                      <button class="preset-chip" id="fillRiskyDraftBtn" type="button">${tr("违规示例", "Risky Sample")}</button>
                      <button class="preset-chip" id="fillSafeDraftBtn" type="button">${tr("合规示例", "Safe Sample")}</button>
                    </div>` : ""}
                </div>
                <textarea id="draftReplyInput" class="textarea-inline" rows="3" placeholder="${tr("输入发给客户的回复…", "Write a reply…")}">${esc(uiState.draftText || "")}</textarea>
                <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
                  <div style="display:flex;gap:6px;flex:1;min-width:220px;flex-wrap:wrap">
                    <select id="replyChannelSel" class="select-inline" style="font-size:12px">
                      <option value="record_only" ${(uiState.replyChannel || "record_only") === "record_only" ? "selected" : ""}>${tr("仅站内留档", "Record Only")}</option>
                      <option value="email" ${uiState.replyChannel === "email" ? "selected" : ""}>${tr("同时发送邮件", "Send via Email")}</option>
                      <option value="whatsapp" ${uiState.replyChannel === "whatsapp" ? "selected" : ""}>${tr("同时发 WhatsApp", "Send via WhatsApp")}</option>
                    </select>
                    ${uiState.replyChannel && uiState.replyChannel !== "record_only" ? `<input id="replyRecipientInp" class="input-inline" style="flex:1;min-width:150px;font-size:12px" value="${esc(uiState.replyRecipient || "")}" placeholder="${uiState.replyChannel === "email" ? tr("收件邮箱 buyer@company.com", "buyer@company.com") : tr("客户 WhatsApp 号码 (+49...)", "+49170...")}" />` : ""}
                  </div>
                  <button class="btn primary sm" id="auditAndSendBtn" type="button">${icon("send", 13)} ${tr("检查并发送", "Check & Send")}</button>
                </div>

                ${auditRes && !auditRes.passed ? `
                  <div class="callout bad" style="display:grid;gap:6px">
                    <strong>${icon("alert", 14)} ${tr(`发现 ${auditRes.risks.length} 项风险`, `${auditRes.risks.length} Risks Found`)}</strong>
                    ${auditRes.risks.map(r => `<div>• ${esc(tAuto(r))}</div>`).join("")}
                    ${auditRes.suggested_en ? `
                      <div class="subtle-box" style="color:var(--ink)">
                        <div><strong>${tr("建议改写", "Suggested")}:</strong> ${esc(auditRes.suggested_en)}</div>
                        ${window.TF_PREFS.lang !== "en" ? `<div class="sub-hint">${esc(auditRes.suggested_zh)}</div>` : ""}
                        <button class="btn primary sm" id="adoptAndSendNowBtn" type="button" style="margin-top:6px">${tr("采用并发送", "Use & Send")}</button>
                      </div>` : ""}
                  </div>` : ""}
              </div>
            </div>`}

          <div class="panel-card">
            <div class="card-head"><h3>${tr("内部留言", "Internal Notes")}</h3></div>
            <div style="display:grid;gap:6px;max-height:170px;overflow-y:auto">
              ${(f.order_chat || []).length ? (f.order_chat || []).map(cmsg => `<div class="subtle-box"><strong>${esc(cmsg.role.toUpperCase())}</strong> ${esc(cmsg.text)} <span class="sub-hint" style="float:right">${esc(cmsg.ts)}</span></div>`).join("") : `<div class="sub-hint">${tr("暂无留言", "No notes yet")}</div>`}
            </div>
            <div style="display:flex;gap:8px">
              <input id="collabChatInp" class="input-inline" style="flex:1" placeholder="${tr("输入内部留言…", "Add an internal note…")}" />
              <button class="btn sm primary" id="collabSendBtn">${tr("发送", "Post")}</button>
            </div>
          </div>
        </div>

        <div style="display:grid;gap:14px">
          ${!fin.isolated ? `
          <div class="panel-card">
            <h3>${tr("报价要求与沟通评分", "Pricing Rules & Quality")}</h3>
            <div class="callout warn">${esc(tAuto(s3.bottom_lines))}</div>
            <div style="display:grid;gap:7px">
              ${Object.entries(s3.scores || {}).map(([k, v]) => {
                const sc = adopted ? Math.min(9, Math.max(8, v + 2)) : v;
                return `<div style="display:grid;grid-template-columns:96px 1fr 38px;align-items:center;gap:8px;font-size:12.5px"><span>${esc(tr(DIM_ZH[k] || k, DIM_EN[k] || k))}</span><div class="score-track"><div class="score-fill ${sc >= 7 ? "ok" : "bad"}" style="width:${sc * 10}%"></div></div><strong>${sc}/10</strong></div>`;
              }).join("")}
            </div>
            ${badFb ? `<button class="btn sm ghost" id="fixHistoryReplyBtn">${adopted ? tr("撤销订正", "Undo") : tr("订正历史失误", "Fix Flagged")}</button>` : ""}
          </div>` : ""}

          <div class="panel-card">
            <div class="card-head"><h3>${tr("跟单备忘", "Reminders")}</h3></div>
            ${orderMemos.map(m => `<div class="subtle-box" style="display:flex;justify-content:space-between;align-items:center;gap:8px">
              <label style="display:flex;align-items:center;gap:7px;cursor:pointer;${m.done ? "text-decoration:line-through;opacity:0.55" : ""}">
                <input type="checkbox" data-memo-toggle="${esc(m.id)}" ${m.done ? "checked" : ""} />
                <span>${esc(tAuto(m.title))} <span class="sub-hint">${esc(m.due_date)}</span></span>
              </label>
            </div>`).join("")}
            <div style="display:flex;gap:6px">
              <input id="newMemoTitle" class="input-inline" style="flex:1" placeholder="${tr("添加备忘…", "Add reminder…")}" />
              <button class="btn sm" id="addMemoBtn">${icon("plus", 13)} ${tr("添加", "Add")}</button>
            </div>
          </div>
        </div>
      </div>`;
  }

  function bind(ctx) {
    const { currentOrder: c, uiState, liveBackend, saveOrderPatch, doOrderAction, saveMemo, rerender, toast } = ctx;
    const s3 = c.stage3_qc || {};
    const badFb = (s3.replies || []).find(r => r.verdict === "bad");

    document.getElementById("toggleMaskBtn")?.addEventListener("click", () => { uiState.maskPii = !uiState.maskPii; rerender(); });
    document.getElementById("draftReplyInput")?.addEventListener("input", e => { uiState.draftText = e.target.value; });
    document.getElementById("replyChannelSel")?.addEventListener("change", e => {
      uiState.replyChannel = e.target.value;
      if (!uiState.replyRecipient) {
        const allText = (s3.messages || []).map(m => m.text).join(" ");
        const em = allText.match(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/);
        const ph = allText.match(/\+\d[\d\s-]{7,}\d/);
        if (uiState.replyChannel === "email" && em) uiState.replyRecipient = em[0];
        if (uiState.replyChannel === "whatsapp" && ph) uiState.replyRecipient = ph[0];
      }
      rerender();
    });
    document.getElementById("replyRecipientInp")?.addEventListener("input", e => { uiState.replyRecipient = e.target.value; });
    document.getElementById("aiReplyHintInp")?.addEventListener("input", e => { uiState.aiReplyHint = e.target.value; });

    async function runAiReply(intent) {
      const useDemo = !!window.AiDemoStudio?.shouldUseDemo(ctx.adminData?.ai_settings, ctx.session?.user?.tenant_id);
      if (!useDemo && !liveBackend) return toast(tr("离线模式暂不可调用 AI 接口", "Live backend required"));
      const mySeq = ++replySeq;
      uiState.aiReplyLoading = true;
      rerender();
      try {
        if (useDemo) {
          const d = await window.AiDemoStudio.draftSalesReply(c, intent, uiState.aiReplyHint || "");
          if (mySeq !== replySeq) return;
          uiState.aiReplyLoading = false;
          uiState.aiReply = d;
          uiState.draftText = "";
          uiState.draftAudit = null;
          rerender();
          await window.AiDemoStudio.streamText(d.reply_en || "", (partial, done) => {
            if (mySeq !== replySeq) return;
            uiState.draftText = partial;
            const inp = document.getElementById("draftReplyInput");
            if (inp) {
              inp.value = partial;
              inp.scrollTop = inp.scrollHeight;
            }
            if (done) toast(tr("AI 英文回复已流式生成，可点击「检查并发送」触发红线质检", "English draft generated — click Check & Send to run QA"));
          }, { delay: 14 });
          return;
        }
        const r = await fetch(`/api/orders/${c.case_id}/ai-reply`, {
          method: "POST",
          headers: ctx.hdrs(),
          body: JSON.stringify({ intent, custom_note: uiState.aiReplyHint || "", lang: "en" }),
        });
        if (mySeq !== replySeq) return;
        const d = await r.json();
        uiState.aiReplyLoading = false;
        if (!r.ok) { toast(d.detail || "AI draft failed"); rerender(); return; }
        uiState.aiReply = d;
        uiState.draftText = d.reply_en || "";
        uiState.draftAudit = null;
        toast(tr("回复草稿已填入输入框", "Draft loaded into box"));
        rerender();
      } catch {
        if (mySeq !== replySeq) return;
        uiState.aiReplyLoading = false;
        toast(tr("AI 接口调用失败", "AI request failed"));
        rerender();
      }
    }
    document.querySelectorAll("[data-ai-reply-intent]").forEach(b => b.addEventListener("click", () => runAiReply(b.dataset.aiReplyIntent)));
    document.getElementById("aiReplyCustomBtn")?.addEventListener("click", () => runAiReply(uiState.aiReplyHint ? "custom" : "hold_price"));
    document.getElementById("fillRiskyDraftBtn")?.addEventListener("click", () => {
      uiState.draftText = "Hi, we can drop price to USD 25 and rush delivery in 5 days declared as general cargo.";
      uiState.draftAudit = null; rerender();
    });
    document.getElementById("fillSafeDraftBtn")?.addEventListener("click", () => {
      uiState.draftText = badFb?.reply || "Hi, we confirm our official FOB quotation with full export compliance certificates and standard 20-day production schedule.";
      uiState.draftAudit = null; rerender();
    });

    async function auditAndMaybeSend(textToSend) {
      const text = (textToSend ?? document.getElementById("draftReplyInput")?.value ?? "").trim();
      uiState.draftText = text;
      if (!text) return toast(tr("请输入回复内容", "Enter reply text first"));
      const mySeq = ++auditSeq;
      let res;
      if (liveBackend) {
        const r = await fetch(`/api/orders/${c.case_id}/audit-draft`, { method: "POST", headers: ctx.hdrs(), body: JSON.stringify({ draft_text: text, bottom_lines: s3.bottom_lines, customer_name: s3.customer_name }) });
        if (mySeq !== auditSeq) return;
        res = await r.json();
      } else {
        const risky = /general\s+cargo|usd\s*25|5\s*days/i.test(text);
        res = { passed: !risky, risks: risky ? ["Price/lead/compliance redline triggered"] : [], suggested_en: badFb?.reply || "Official FOB quote confirmed.", suggested_zh: "" };
      }
      uiState.draftAudit = res;
      if (!res.passed) { toast(tr("回复草稿存在价格或合规风险，请修改后再发", "Please review pricing or compliance issues before sending")); rerender(); return; }
      const ch = uiState.replyChannel || "record_only";
      const recp = (document.getElementById("replyRecipientInp")?.value || uiState.replyRecipient || "").trim();
      if (liveBackend) {
        const sr = await fetch(`/api/orders/${c.case_id}/send-reply`, {
          method: "POST",
          headers: ctx.hdrs(),
          body: JSON.stringify({ text, channel: ch, recipient: recp }),
        });
        const sd = await sr.json();
        if (!sr.ok) { toast(sd.detail || "Send failed"); rerender(); return; }
        if (sd.order && ctx.replaceLocalOrder) ctx.replaceLocalOrder(sd.order);
        uiState.draftText = ""; uiState.draftAudit = null;
        toast(sd.delivery?.detail || tr("回复已发送", "Reply sent"));
        rerender();
        return;
      }
      const msg = { ts: new Date().toTimeString().slice(0, 5), from_me: true, text };
      s3.messages.push(msg);
      saveOrderPatch(c.case_id, { append_message: msg });
      uiState.draftText = ""; uiState.draftAudit = null;
      toast(tr("回复已发送", "Reply sent"));
      rerender();
    }

    document.getElementById("auditAndSendBtn")?.addEventListener("click", () => auditAndMaybeSend());
    document.getElementById("adoptAndSendNowBtn")?.addEventListener("click", () => {
      if (uiState.draftAudit?.suggested_en) auditAndMaybeSend(uiState.draftAudit.suggested_en);
    });
    document.getElementById("fixHistoryReplyBtn")?.addEventListener("click", () => { uiState.adoptedFix = !uiState.adoptedFix; rerender(); });

    document.getElementById("collabSendBtn")?.addEventListener("click", () => {
      const txt = (document.getElementById("collabChatInp")?.value || "").trim();
      if (txt) doOrderAction(c.case_id, "post_chat", { text: txt });
    });
    document.getElementById("addMemoBtn")?.addEventListener("click", () => {
      const title = (document.getElementById("newMemoTitle")?.value || "").trim();
      if (title) saveMemo({ title, order_id: c.case_id, due_date: "2026-12-03", repeat: "daily" });
    });
    document.querySelectorAll("[data-memo-toggle]").forEach(chk => chk.addEventListener("change", () => saveMemo({ toggle_id: chk.dataset.memoToggle })));
  }

  return { render, bind };
})();
