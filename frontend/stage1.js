/* 环节 1：多角色寻源派单、供方选标联动成本、出口退税核价与目的国清关合规（支持利润隔离与暂不采购） */
window.Stage1View = (() => {
  let reqSeq = 0;
  const esc = s => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  function renderComplianceCard(res) {
    const isOk = res.status === "grounded";
    const cites = (res.citations || []).map(ct => `
      <div class="subtle-box" style="border-left:3px solid var(--primary);margin-top:8px">
        <div style="font-weight:700;font-size:12.8px">${esc(tAuto(ct.title))} <span class="badge info">HS ${esc(ct.hs_code)}</span></div>
        <div style="font-size:12.3px;margin-top:3px;color:var(--ink-secondary)">${esc(tAuto(ct.excerpt))}</div>
        <div class="sub-hint" style="margin-top:4px">${tr("法规依据", "Source")}: ${esc(tAuto(ct.source_doc))}</div>
      </div>`).join("");
    return `
      <div class="callout ${isOk ? "ok" : "warn"}">
        <div style="font-weight:600;margin-bottom:4px">${isOk ? tr("已匹配目的国合规要求", "Compliance Verified") : tr("暂无该国法规记录，请人工核实", "No record found · Verify manually")}</div>
        ${!cites ? `<div>${esc(res.answer || tr("当前法规库未收录该条目，请联系清关代理核实。", "Not indexed. Confirm requirements with customs broker."))}</div>` : ""}
      </div>${cites}`;
  }

  function render(ctx) {
    const { currentOrder: c, uiState, role } = ctx;
    const isProc = window.TF_ROLES?.isProc(role);
    const isSales = window.TF_ROLES?.isSales(role);
    const isSalesAppr = window.TF_ROLES?.isSalesApprover(role);
    const isProcAppr = window.TF_ROLES?.isProcApprover(role);
    const f = c.fulfillment || {};
    const s1 = c.stage1_sourcing;
    const wf = c.workflow || { margin_pct: 22, fx_rate: s1.fx_rate_cny_per_usd, port_fee_cny: 3200, selected_supplier_idx: 0 };
    const fin = window.DashboardView.calcOrderFinancials(c);
    const activeRes = uiState.customCompliance || s1.compliance_grounded;
    const bom = c.stage2_doc.extracted_bom || [];
    const quotedRows = fin.isolated ? [] : window.Deliverables.computeQuotedRows(c);
    const mediaAll = Array.isArray(f.inquiry_media) ? f.inquiry_media : [];
    const inquiryMedia = mediaAll.filter(m => m.category !== "factory_sample");
    const factoryMedia = mediaAll.filter(m => m.category === "factory_sample");
    const awaitingCost = f.service_type !== "freight" && fin.goodsCny <= 0;
    const offerRev = f.offer_review_status || "approved";
    const quoteAppr = f.quote_approval_status || "none";
    const lostRev = f.lost_review_status || "none";
    const inqChk = f.inquiry_check && f.inquiry_check.total_checks ? f.inquiry_check : null;
    const recStage = c.record_stage || f.record_stage || ((f.deposit_status === "paid" || f.balance_status === "paid") ? "order" : "inquiry");
    const fmtSize = b => b >= 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round((b || 0) / 1024))} KB`;
    const renderMediaTile = m => `
      <div class="inq-media-card">
        <div class="inq-media-thumb">
          ${m.kind === "image" ? `<img src="${esc(m.url)}" alt="${esc(m.filename)}" data-s1-zoom="${esc(m.url)}" />` : ""}
          ${m.kind === "video" ? `<video src="${esc(m.url)}" controls preload="metadata"></video>` : ""}
          ${m.kind === "doc" ? `<div class="inq-doc-badge">${icon("orders", 22)}<span>${esc((m.ext || ".DOC").replace(".", "").toUpperCase())}</span><span style="font-weight:400;opacity:0.75">${fmtSize(m.size_bytes)}</span></div>` : ""}
        </div>
        <div class="inq-media-meta">
          <div class="inq-media-name" title="${esc(m.filename)}">${esc(m.filename)}</div>
          <div class="inq-media-acts">
            <a class="btn sm ghost" style="padding:2px 6px;font-size:11px;text-decoration:none" href="${esc(m.url)}" download="${esc(m.filename)}">${icon("download", 11)} ${tr("下载", "Save")}</a>
            ${(isSales || role === "ceo") && m.category !== "factory_sample" ? `<button type="button" class="inq-vis-btn ${m.visible_to_procurement !== false ? "on" : ""}" data-s1-mvis="${esc(m.id)}">${m.visible_to_procurement !== false ? tr("采购可见", "Visible") : tr("仅业务", "Private")}</button>` : ""}
            ${(role === "ceo" || isSales || (isProc && window.TF_ROLES?.isProc(m.uploaded_role))) ? `<button type="button" class="pl-icon-btn danger" style="width:22px;height:22px" data-s1-mrm="${esc(m.id)}" title="${tr("删除", "Delete")}">${icon("trash", 11)}</button>` : ""}
          </div>
        </div>
      </div>`;

    return `
      <div class="split-7-5">
        <div style="display:grid;gap:14px">
          ${offerRev === "pending_manager" ? `
            <div class="callout warn" id="s1OfferReviewBanner" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
              <span>${icon("userCheck", 14)} <strong>${tr("采购回盘待经理审定", "Offer Awaiting Procurement Manager Review")}</strong></span>
              ${isProcAppr ? `
                <div class="chip-row">
                  <button type="button" class="btn success sm" id="s1ApproveOfferBtn">${icon("check", 13)} ${tr("审定回盘放行", "Approve Offer")}</button>
                  <button type="button" class="btn danger sm" id="s1RejectOfferIntBtn">${tr("退回重谈", "Return to Buyer")}</button>
                </div>` : ""}
            </div>` : ""}
          ${offerRev === "rejected" ? `
            <div class="callout bad">${icon("alert", 14)} <strong>${tr("采购经理退回重谈", "Returned by Procurement Manager")}:</strong> ${esc(f.offer_review_note || tr("请补充工厂比价或重新议价后提交", "Please re-negotiate and re-submit"))}</div>` : ""}
          ${!fin.isolated && quoteAppr === "pending_manager" ? `
            <div class="callout warn" id="s1QuoteReviewBanner" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
              <span>${icon("userCheck", 14)} <strong>${tr("报价 / 正式 PI 待业务经理复核", "Quote / PI Pending Sales Manager Approval")}</strong> · ${esc(f.quote_approval_reason || "")}</span>
              ${isSalesAppr ? `
                <div class="chip-row">
                  <button type="button" class="btn success sm" id="s1ApproveQuoteBtn">${icon("check", 13)} ${tr("批准报价 / PI", "Approve Quote/PI")}</button>
                  <button type="button" class="btn danger sm" id="s1RejectQuoteBtn">${tr("退回调价", "Reject")}</button>
                </div>` : `<span class="badge warn">${tr("审批中", "Pending")}</span>`}
            </div>` : ""}
          ${!fin.isolated && quoteAppr === "rejected" ? `
            <div class="callout bad">${icon("alert", 14)} <strong>${tr("业务经理退回调价", "Quote Returned by Sales Manager")}:</strong> ${esc(f.quote_approval_note || "")}</div>` : ""}

          ${recStage === "inquiry" && (isSales || role === "ceo") ? `
            <div class="callout info" style="display:grid;gap:8px">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
                <strong>${tr("询盘跟进中", "Active Inquiry")}</strong>
                <div class="chip-row">
                  <button type="button" class="btn success sm" id="s1ConvertOrderBtn">${icon("check", 13)} ${tr("回签 PI · 转正式单", "Convert to Order")}</button>
                  <button type="button" class="btn danger sm" id="s1ToggleLostBtn">${tr("标记丢单", "Mark Lost")}</button>
                </div>
              </div>
              ${uiState.showLostForm ? `
                <div class="subtle-box" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;color:var(--ink)">
                  <select id="s1LostReasonSel" class="select-inline">
                    ${[tr("价格偏高", "Price too high"), tr("交期太长", "Lead time too long"), tr("资质认证不符", "Missing certification"), tr("客户取消或失联", "Buyer cancelled / ghosted")].map(rs => `<option value="${esc(rs)}">${esc(rs)}</option>`).join("")}
                  </select>
                  <input id="s1LostNoteInp" class="input-inline flex-field" placeholder="${tr("补充说明（选填，如客户目标价差距）", "Optional note…")}" />
                  <button type="button" class="btn danger sm" id="s1ConfirmLostBtn">${tr("确认归档丢单", "Confirm Lost")}</button>
                </div>` : ""}
            </div>` : ""}
          ${recStage === "lost" ? `
            <div class="callout bad" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
              <span>${icon("alert", 14)} <strong>${tr("该询盘已归档为丢单", "Inquiry Closed Lost")}</strong> · ${tr("原因", "Reason")}: ${esc(f.lost_reason || "—")}${f.lost_note ? `（${esc(f.lost_note)}）` : ""}${lostRev === "pending_manager" ? ` · <span class="badge warn">${tr("待业务经理复核", "Pending Mgr Review")}</span>` : ""}</span>
              <div class="chip-row">
                ${isSalesAppr && lostRev === "pending_manager" ? `<button type="button" class="btn sm" id="s1ConfirmLostMgrBtn">${icon("check", 13)} ${tr("确认归档", "Confirm Lost")}</button>` : ""}
                ${(isSales || role === "ceo") ? `<button type="button" class="btn primary sm" id="s1ReopenInqBtn">${icon("rotateCcw", 13)} ${isSalesAppr && lostRev === "pending_manager" ? tr("经理接手挽回", "Rescue & Reopen") : tr("重新激活跟进", "Reopen Inquiry")}</button>` : ""}
              </div>
            </div>` : ""}
          ${c.ownership?.in_public_pool && recStage !== "lost" ? `<div class="callout warn" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap"><span>${icon("userCheck", 14)} ${tr("待认领询盘", "Unclaimed Inquiry")} · ${tr("业务", "Sales")} ${esc(c.ownership.owner_sales_name)}</span>${isProc ? `<button class="btn success sm" id="s1ClaimPoolBtn">${tr("认领", "Claim")}</button>` : ""}</div>` : ""}
          ${f.unlock_reason ? `<div class="callout warn">${icon("alert", 14)} <strong>${tr("重报说明", "Re-quote Note")}:</strong> ${esc(f.unlock_reason)}</div>` : ""}

          <div class="panel-card">
            <div class="card-head">
              <h3>${tr("询盘需求与图纸附件", "Inquiry Specs & Attachments")}</h3>
              ${(isSales || role === "ceo" || isProc) ? `
                <div class="chip-row">
                  ${(isProc || role === "ceo") && f.service_type !== "freight" ? `<button type="button" class="btn sm" id="s1GenFactoryRfqBtn" ${uiState.factoryRfqBusy ? "disabled" : ""}>${icon("sparkles", 13)} ${uiState.factoryRfqBusy ? tr("生成中…", "Generating…") : tr("脱敏询价单", "Factory RFQ")}</button>` : ""}
                  <label class="btn sm" for="s1AddMediaInp" style="cursor:pointer">${icon("upload", 13)} ${isProc ? tr("上传样品", "Sample") : tr("追加附件", "Attach")}</label>
                  <input type="file" id="s1AddMediaInp" multiple accept="image/*,video/*,.pdf,.docx,.xlsx,.csv,.eml,.txt,.md,.step,.stp,.dwg,.dxf,.zip" hidden />
                </div>` : ""}
            </div>
            <div class="subtle-box" style="white-space:pre-wrap;line-height:1.6;font-size:13px">${esc(f.inquiry_requirements || tAuto(s1.inquiry_summary))}</div>
            <div class="chip-row">
              <span class="badge info">${esc(tPort(s1.destination_port))}</span>
              <span class="badge neutral">${esc(tAuto(f.incoterm || s1.incoterm))}${fin.isolated ? "" : ` · ${esc(f.currency || "USD")}`}</span>
              ${f.dispatch_urgency === "urgent" ? `<span class="badge warn">${tr("加急", "Urgent")}</span>` : ""}
            </div>
            ${uiState.factoryRfq ? `
              <div class="subtle-box" id="s1FactoryRfqBox" style="display:grid;gap:8px;border-color:var(--primary-border)">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
                  <strong style="font-size:12.5px;display:inline-flex;align-items:center;gap:6px">${icon("check", 13)} ${tr("脱敏工厂询价单", "Factory RFQ")}</strong>
                  <div class="chip-row">
                    <button type="button" class="btn primary sm" id="s1CopyFactoryRfqBtn">${tr("复制", "Copy")}</button>
                    <button type="button" class="btn sm ghost" id="s1CloseFactoryRfqBtn">${tr("收起", "Hide")}</button>
                  </div>
                </div>
                <textarea id="s1FactoryRfqTxt" class="input-inline full-w" rows="7" style="font-size:12.5px;line-height:1.55;resize:vertical">${esc(uiState.factoryRfqStream ?? uiState.factoryRfq.rfq_text_zh)}</textarea>
              </div>` : ""}
            ${inqChk ? `
              <div class="subtle-box" style="display:grid;gap:5px;font-size:12px">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap">
                  <strong>${icon("sparkles", 12)} ${isProc ? tr("采购询价要点", "Sourcing Checklist") : tr(`询盘信息完整度：${esc(inqChk.completeness_score)} 分`, `Inquiry Completeness: ${esc(inqChk.completeness_score)}/100`)}</strong>
                  ${!isProc && (inqChk.missing_items || []).length ? `<span class="badge warn">${tr(`缺 ${inqChk.missing_items.length} 项待确认`, `${inqChk.missing_items.length} missing`)}</span>` : ""}
                </div>
                ${isProc
                  ? `<ul style="margin:0;padding-left:18px;display:grid;gap:2px;color:var(--muted)">${(inqChk.procurement_checklist_zh || []).map(tp => `<li>${esc(tp)}</li>`).join("")}</ul>`
                  : ((inqChk.missing_items || []).length ? `<div class="chip-row">${inqChk.missing_items.map(m => `<span class="badge warn">${esc(tr(m.label_zh, m.label_en))}</span>`).join("")}</div>` : `<span class="sub-hint">${tr("客户关键规格、认证、包装与条款要素完整。", "All key RFQ elements verified.")}</span>`)}
              </div>` : ""}
            ${!fin.isolated && f.client_target_note ? `<div class="callout info" style="font-size:12.2px"><strong>${tr("客户目标价参考（仅业务/管理可见）", "Client Target Price (Private)")}:</strong> ${esc(f.client_target_note)}</div>` : ""}
            ${inquiryMedia.length ? `<div class="inq-media-grid">${inquiryMedia.map(renderMediaTile).join("")}</div>` : ""}
            ${factoryMedia.length ? `
              <div style="display:grid;gap:8px;padding-top:8px;border-top:1px dashed var(--border)">
                <strong style="font-size:12.5px">${tr("采购回传 · 工厂实拍样品图 / 视频", "Procurement · Factory Sample Media")}</strong>
                <div class="inq-media-grid">${factoryMedia.map(renderMediaTile).join("")}</div>
              </div>` : ""}
          </div>

          <div class="panel-card">
            <div class="card-head">
              <h3>${f.service_type === "freight" ? tr("海运报价", "Freight Quote") : (fin.isolated ? tr("采购成本", "Factory Cost") : tr("核价核算", "Pricing"))}</h3>
              <div class="chip-row">
                ${!fin.isolated ? `<button class="btn sm" id="dispatchUrgentBtn">${tr("加急催价", "Urgent")}</button>` : ""}
                ${role === "sales" && !awaitingCost && offerRev !== "pending_manager" && quoteAppr !== "approved" ? `<button class="btn sm" id="s1ReqQuoteApprBtn">${icon("userCheck", 13)} ${tr("提交经理审 PI", "Request PI Approval")}</button>` : ""}
                ${!fin.isolated ? `<button class="btn primary sm" id="savePricingBtn" ${awaitingCost ? "disabled" : ""}>${tr("保存核价", "Save & QT")}</button>` : ""}
              </div>
            </div>

            ${awaitingCost ? `<div class="callout warn">${icon("alert", 14)} ${tr("待采购提交含税报价", "Awaiting factory quote")}</div>` : ""}

            ${!fin.isolated && f.service_type !== "freight" && !awaitingCost ? `
              <div class="pricing-grid-4 subtle-box">
                <label class="field-lbl">${tr("毛利率 %", "Margin %")}<input type="number" id="prcMargin" class="input-inline full-w" style="margin-top:3px;font-weight:600" value="${wf.margin_pct}" /></label>
                <label class="field-lbl">${tr("汇率", "FX Rate")}<input type="number" id="prcFx" step="0.02" class="input-inline full-w" style="margin-top:3px;font-weight:600" value="${wf.fx_rate}" /></label>
                <label class="field-lbl">${tr("退税率 %", "Rebate %")}<input type="number" id="prcRebate" step="1" class="input-inline full-w" style="margin-top:3px;font-weight:600" value="${f.tax_rebate_pct ?? 13}" /></label>
                <label class="field-lbl">${tr("港杂 (¥)", "Port Fee ¥")}<input type="number" id="prcPort" step="100" class="input-inline full-w" style="margin-top:3px;font-weight:600" value="${wf.port_fee_cny}" /></label>
              </div>
              <div class="callout info" style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px">
                <span>${tr("货值", "Goods")} <strong>¥${fin.goodsCny.toLocaleString()}</strong></span>
                <span>${tr("退税", "Rebate")} <strong>+¥${fin.rebateCny.toLocaleString()}</strong></span>
                <span>${tr("报价", "Total")} <strong>${fin.currency} ${fin.revenueUsd.toLocaleString()}</strong></span>
                <span>${tr("净利", "Profit")} <strong style="color:var(--ok)">+${fin.currency} ${fin.profitUsd.toLocaleString()}</strong></span>
              </div>` : ""}

            ${f.service_type === "freight" ? `
              <div class="table-scroll"><table class="data-table">
                <thead><tr><th>${tr("费用项", "Item")}</th><th>${tr("成本 (USD)", "Cost")}</th>${!fin.isolated ? `<th>${tr("报价 (USD)", "Quote")}</th>` : ""}</tr></thead>
                <tbody>${(f.freight_lines || []).map(fl => `<tr><td><strong>${esc(fl.item)}</strong></td><td>\$${esc(fl.cost_usd)}</td>${!fin.isolated ? `<td><strong>\$${esc(fl.client_usd)}</strong></td>` : ""}</tr>`).join("")}</tbody>
              </table></div>` : `
              <div style="overflow-x:auto">
                <table class="data-table">
                  <thead><tr><th>SKU</th><th>${tr("品名规格", "Item")}</th><th>${tr("数量", "Qty")}</th><th>${tr("成本 (¥)", "Cost ¥")}</th>${!fin.isolated ? `<th>${tr("对外单价", "Unit")}</th>` : ""}<th>${tr("状态", "Status")}</th></tr></thead>
                  <tbody>
                    ${bom.map((b, idx) => {
                      const qr = quotedRows.find(q => q.model === b.model);
                      const hold = !!b.not_procured;
                      return `<tr style="${hold ? "opacity:0.5;text-decoration:line-through" : ""}">
                        <td><code>${esc(b.model)}</code></td>
                        <td>${esc(tr(b.demand, b.name_en || b.demand))} · ${esc(tAuto(b.spec))}</td>
                        <td>${esc(b.qty)}</td>
                        <td>¥${esc(b.unit_price_cny)}</td>
                        ${!fin.isolated ? `<td><strong>${qr ? `${esc(fin.currency)} ${qr.unitUsd.toFixed(2)}` : "—"}</strong></td>` : ""}
                        <td><button class="btn sm ${hold ? "danger" : "ghost"}" data-hold-sku="${esc(b.model)}">${hold ? tr("已暂停", "Hold") : tr("正常", "Active")}</button></td>
                      </tr>`;
                    }).join("")}
                  </tbody>
                </table>
              </div>`}
          </div>

          ${f.service_type !== "freight" ? `
          <div class="panel-card">
            <div class="card-head">
              <h3>${tr("供应商比价", "Supplier Offers")}</h3>
              <div class="chip-row">
                ${role !== "finance" ? `<button type="button" class="btn primary sm" id="s1RunNegAdviseBtn" ${uiState.negAdviseBusy ? "disabled" : ""}>${icon("sparkles", 13)} ${uiState.negAdviseBusy ? tr("评估中…", "Analyzing…") : tr("AI 议价评估", "Negotiation Advisor")}</button>` : ""}
                ${!fin.isolated ? `<button class="btn danger sm" id="rejectOfferBtn">${tr("驳回重报", "Re-quote")}</button>` : ""}
                ${s1.filtered_out_low_score ? `<button class="btn sm ghost" id="toggleRejBtn">${uiState.showRejected ? tr("隐藏淘汰", "Hide") : `${tr("已筛除", "Filtered")} (${esc(s1.filtered_out_low_score)})`}</button>` : ""}
              </div>
            </div>
            ${uiState.negAdvise ? (() => {
              const na = uiState.negAdvise;
              const tone = na.verdict === "good" ? "ok" : (na.verdict === "high" ? "bad" : "warn");
              return `
              <div class="subtle-box" id="s1NegAdviseBox" style="display:grid;gap:10px;border-color:var(--primary-border)">
                <div class="callout ${tone}" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
                  <strong>${esc(na.headline)}</strong>
                  <div class="chip-row">
                    ${na.current_price_cny > 0 ? `<span class="badge ${tone}">${na.delta_pct > 0 ? "+" : ""}${esc(na.delta_pct)}% vs ${tr("基准", "Benchmark")}</span>` : ""}
                    <button type="button" class="btn sm ghost" id="s1CloseNegAdviseBtn">${tr("收起", "Hide")}</button>
                  </div>
                </div>
                ${na.current_price_cny > 0 ? `
                  <div class="grid-3">
                    <div class="subtle-box" style="padding:8px 10px">
                      <div class="sub-hint">${tr("参考基准底价", "Benchmark")}</div>
                      <strong style="font-size:15px">¥${esc(na.benchmark_price_cny)}</strong>
                      <div class="sub-hint" style="margin-top:2px">${esc(na.benchmark_source)}</div>
                    </div>
                    <div class="subtle-box" style="padding:8px 10px">
                      <div class="sub-hint">${tr("建议还价目标区间", "Target Range")}</div>
                      <strong style="font-size:15px;color:var(--primary)">¥${esc(na.target_low_cny)} – ¥${esc(na.target_high_cny)}</strong>
                      <div class="sub-hint" style="margin-top:2px">${esc(na.sku_model)} · ${esc(na.order_qty)} ${tr("件", "pcs")}</div>
                    </div>
                    <div class="subtle-box" style="padding:8px 10px">
                      <div class="sub-hint">${tr("谈成预计降本", "Est. Savings")}</div>
                      <strong style="font-size:15px;color:var(--ok)">${na.estimated_saving_cny > 0 ? `¥${Number(na.estimated_saving_cny).toLocaleString()}` : tr("已近底价", "At Floor")}</strong>
                      <div class="sub-hint" style="margin-top:2px">${tr("含 13% 专票口径", "13% VAT incl.")}</div>
                    </div>
                  </div>
                  <div style="display:grid;gap:4px;font-size:12.3px">
                    <strong>${tr("议价要点", "Levers")}</strong>
                    <ul style="margin:0;padding-left:18px;display:grid;gap:3px;color:var(--ink-secondary)">
                      ${(na.levers || []).map(lv => `<li>${esc(lv)}</li>`).join("")}
                    </ul>
                  </div>
                  ${na.script_zh ? `
                    <div style="display:grid;gap:6px">
                      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
                        <strong style="font-size:12.3px">${tr("还价话术", "Script")}</strong>
                        <button type="button" class="btn sm" id="s1CopyNegScriptBtn">${tr("复制", "Copy")}</button>
                      </div>
                      <textarea id="s1NegScriptTxt" class="input-inline full-w" rows="2" style="font-size:12.4px;line-height:1.5;resize:vertical">${esc(uiState.negScriptStream ?? na.script_zh)}</textarea>
                    </div>` : ""}` : ""}
              </div>`;
            })() : ""}
            <div class="table-scroll">
              <table class="data-table">
                <thead><tr><th>${tr("选用", "Pick")}</th><th>${tr("供应商", "Supplier")}</th><th>${tr("单价 / 交期", "Cost / Lead")}</th><th>MOQ</th><th>${tr("评估", "Notes")}</th></tr></thead>
                <tbody>
                  ${s1.candidates.length ? s1.candidates.map((x, idx) => `<tr class="${idx === wf.selected_supplier_idx ? "rec-row" : ""}">
                    <td><input type="radio" name="selSup" class="sup-radio" data-sidx="${idx}" ${idx === wf.selected_supplier_idx ? "checked" : ""} /></td>
                    <td><strong>${esc(tAuto(x.supplier_alias))}</strong> <span class="badge neutral">${esc(tAuto(x.platform))}</span></td>
                    <td><strong>¥${esc(x.unit_price_cny)}</strong> · ${esc(x.lead_time_days)}${tr("天", "d")}</td>
                    <td>${esc(x.moq)}</td>
                    <td><span class="badge ok">${esc(x.score)}</span> ${esc(tAuto(x.note))}</td>
                  </tr>`).join("") : `<tr><td colspan="5" style="text-align:center;padding:16px" class="sub-hint">${tr("尚无工厂报价", "No supplier offers yet")}</td></tr>`}
                  ${uiState.showRejected ? (s1.rejected_candidates || []).map(x => `<tr class="rej-row"><td><span class="badge bad">✕</span></td><td>${esc(tAuto(x.supplier_alias))}</td><td>¥${esc(x.unit_price_cny)}</td><td>${esc(x.moq)}</td><td>${esc(tAuto(x.note))}</td></tr>`).join("") : ""}
                </tbody>
              </table>
            </div>

            ${(isProc || role === "ceo") ? (() => {
              const df = uiState.offerDraft || {};
              return `
              <div class="subtle-box" style="display:grid;gap:8px">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
                  <strong style="font-size:12.5px">${tr("录入工厂报价", "Add Quote")}</strong>
                  <button type="button" class="btn sm" id="s1ToggleParseQuoteBtn">${icon("sparkles", 12)} ${uiState.showQuoteParser ? tr("收起", "Hide") : tr("解析微信报价", "Parse Quote")}</button>
                </div>
                ${uiState.showQuoteParser ? `
                  <div class="subtle-box" style="display:grid;gap:6px;background:var(--surface)">
                    ${ctx.session?.user?.tenant_id === "ten-default" ? `<div style="display:flex;justify-content:flex-end"><button type="button" class="preset-chip" id="s1SampleFactoryQuoteBtn">${tr("示例报价", "Sample")}</button></div>` : ""}
                    <textarea id="s1RawFactoryQuoteInp" class="input-inline full-w" rows="2" placeholder="${tr("粘贴工厂微信报价…", "Paste factory quote…")}">${esc(uiState.rawFactoryQuoteText || "")}</textarea>
                    <div style="display:flex;justify-content:flex-end">
                      <button type="button" class="btn primary sm" id="s1RunParseQuoteBtn" ${uiState.parseQuoteBusy ? "disabled" : ""}>${uiState.parseQuoteBusy ? tr("解析中…", "Parsing…") : tr("填入表单", "Fill Form")}</button>
                    </div>
                  </div>` : ""}
                ${(uiState.parsedQuoteWarnings || []).length ? `
                  <div class="callout warn" style="display:grid;gap:3px;font-size:12px">
                    ${uiState.parsedQuoteWarnings.map(w => `<div>• ${esc(w)}</div>`).join("")}
                  </div>` : ""}
                <div class="grid-3">
                  <div><label class="field-lbl">${tr("工厂名称", "Factory Name")}</label><input id="newSupName" class="input-inline full-w" value="${esc(df.supplier_alias ?? "")}" placeholder="${tr("如：永康精工杯业厂", "Factory name")}" /></div>
                  <div><label class="field-lbl">${tr("含13%专票单价 (¥)", "13% VAT Cost (¥)")}</label><input id="newSupPrice" type="number" step="0.5" class="input-inline full-w" value="${esc(df.unit_price_cny ?? "")}" placeholder="¥" /></div>
                  <div><label class="field-lbl">${tr("MOQ / 交期(天)", "MOQ / Lead Days")}</label><div style="display:flex;gap:6px"><input id="newSupMoq" type="number" class="input-inline" style="width:50%" value="${esc(df.moq ?? 100)}" placeholder="MOQ" /><input id="newSupLead" type="number" class="input-inline" style="width:50%" value="${esc(df.lead_time_days ?? 18)}" placeholder="${tr("天", "d")}" /></div></div>
                </div>
                <div class="pl-fields-5">
                  <div class="pl-field"><label class="pl-flbl">${tr("箱长(选填)", "L (opt)")}</label><div class="pl-inp-unit"><input id="newSupL" type="number" value="${esc(df.carton_l_cm || "")}" placeholder="52" /><span class="pl-unit">cm</span></div></div>
                  <div class="pl-field"><label class="pl-flbl">${tr("箱宽", "W")}</label><div class="pl-inp-unit"><input id="newSupW" type="number" value="${esc(df.carton_w_cm || "")}" placeholder="38" /><span class="pl-unit">cm</span></div></div>
                  <div class="pl-field"><label class="pl-flbl">${tr("箱高", "H")}</label><div class="pl-inp-unit"><input id="newSupH" type="number" value="${esc(df.carton_h_cm || "")}" placeholder="34" /><span class="pl-unit">cm</span></div></div>
                  <div class="pl-field"><label class="pl-flbl">${tr("单箱重", "Wt")}</label><div class="pl-inp-unit"><input id="newSupKg" type="number" step="0.5" value="${esc(df.carton_kg || "")}" placeholder="18" /><span class="pl-unit">kg</span></div></div>
                  <div class="pl-field"><label class="pl-flbl">${tr("只/箱", "Pcs/Ctn")}</label><div class="pl-inp-unit"><input id="newSupPpc" type="number" value="${esc(df.pcs_per_carton || "")}" placeholder="20" /><span class="pl-unit">${tr("只", "pcs")}</span></div></div>
                </div>
                <div style="display:flex;justify-content:flex-end">
                  <button class="btn primary sm" id="submitNewOfferBtn">${tr("提交报价", "Submit")}</button>
                </div>
              </div>`;
            })() : ""}
          </div>` : ""}
        </div>

        <div style="display:grid;gap:14px">
          <div class="panel-card">
            <h3>${tr("清关合规", "Compliance")}</h3>
            <div class="chip-row">
              <button class="preset-chip ${!uiState.customCompliance ? "active" : ""}" id="compDefaultBtn">${tr("本单法规", "This Order")}</button>
              ${ctx.session?.user?.tenant_id === "ten-default" ? `<button class="preset-chip" id="compRefusalBtn">${tr("未收录国家示例", "Uncovered Country")}</button>` : ""}
            </div>
            <div style="display:flex;gap:8px">
              <input id="compQInput" class="input-inline" style="flex:1" value="${esc(uiState.customComplianceQ || "")}" placeholder="${tr("输入国家或认证查询…", "Search CE / FDA / customs…")}" />
              <button class="btn primary sm" id="compRunBtn">${tr("查询", "Check")}</button>
            </div>
            ${renderComplianceCard(activeRes)}
          </div>

          ${!fin.isolated ? `
          <div class="panel-card">
            <div class="card-head">
              <h3>${tr("报价版本历史", "Quote Versions")}</h3>
              <button class="btn sm" id="saveQuoteVerBtn" type="button">${icon("plus", 13)} ${tr("留存版本", "Save Version")}</button>
            </div>
            ${(uiState.quoteVersions || []).length ? `
              <div style="display:grid;gap:6px">
                ${(uiState.quoteVersions || []).slice(0, 6).map((v, i, arr) => {
                  const prev = arr[i + 1];
                  const diff = prev ? Number((v.total_usd - prev.total_usd).toFixed(2)) : 0;
                  return `<div class="subtle-box" style="display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:12px">
                    <div><strong>V${esc(v.version_no)}</strong> · ${esc(v.note)} <div class="sub-hint">${esc(v.created_by)} · ${tr("毛利", "Margin")} ${esc(v.margin_pct)}% · FX ${esc(v.fx_rate)}</div></div>
                    <div style="text-align:right">
                      <strong>${esc(v.currency)} ${Number(v.total_usd).toLocaleString()}</strong>
                      ${prev ? `<div class="sub-hint" style="color:${diff >= 0 ? "var(--ok)" : "var(--warn)"}">${diff >= 0 ? "+" : ""}${diff.toLocaleString()} vs V${esc(prev.version_no)}</div>` : ""}
                    </div>
                  </div>`;
                }).join("")}
              </div>` : ""}
          </div>

          <div class="panel-card">
            <div class="card-head">
              <h3>${tr("单证一致性核验", "Document Cross-Check")}</h3>
              <div class="chip-row">
                <button class="btn sm" id="runDocVerifyBtn" type="button">${tr("核验单证", "Verify Docs")}</button>
                <button class="btn primary sm" id="exportOrderXlsxBtn" type="button">Excel (.xlsx)</button>
              </div>
            </div>
            ${uiState.docCheck ? `
              <div class="callout ${uiState.docCheck.passed ? "ok" : "warn"}" style="display:flex;justify-content:space-between;align-items:center">
                <strong>${uiState.docCheck.passed ? tr("单证交叉核验通过", "Cross-Check Passed") : tr("存在待补全项", "Action Required")}</strong>
                <span class="badge ${uiState.docCheck.passed ? "ok" : "warn"}">${uiState.docCheck.score} / 100</span>
              </div>
              <div style="display:grid;gap:5px">
                ${(uiState.docCheck.checks || []).map(ch => `
                  <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:12px;padding:4px 0;border-bottom:1px solid var(--border)">
                    <span><strong>${esc(tr(ch.label_zh, ch.label_en))}</strong><div class="sub-hint">${esc(tr(ch.detail_zh, ch.detail_en))}</div></span>
                    <span class="badge ${ch.status === "ok" ? "ok" : (ch.status === "warn" ? "warn" : "bad")}">${ch.status.toUpperCase()}</span>
                  </div>`).join("")}
              </div>` : ""}
          </div>` : ""}

          <div class="panel-card">
            <div class="card-head">
              <h3 style="display:inline-flex;align-items:center;gap:6px">${icon("sparkles", 15)} ${tr("出运前核查", "Pre-Shipment Check")}</h3>
              <button class="btn primary sm" id="runAiAuditBtn" type="button" ${uiState.aiAuditLoading ? "disabled" : ""}>${uiState.aiAuditLoading ? tr("核查中…", "Checking…") : tr("开始核查", "Run Check")}</button>
            </div>
            ${uiState.aiAudit ? `
              <div class="callout ${uiState.aiAudit.risk_level === "high" ? "bad" : (uiState.aiAudit.risk_level === "medium" ? "warn" : "ok")}" style="display:grid;gap:5px">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap">
                  <strong>${esc(uiState.aiAudit.headline)}</strong>
                  ${uiState.aiAudit.engine_label ? `<span class="badge info">${esc(uiState.aiAudit.engine_label)}</span>` : ""}
                </div>
                <div class="sub-hint">${esc(uiState.aiAudit.container_advice)}</div>
              </div>
              <div style="display:grid;gap:6px">
                ${(uiState.aiAudit.findings || []).map(fd => `
                  <div class="subtle-box" style="display:grid;gap:3px;font-size:12.2px">
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
                      <strong>${esc(fd.title)}</strong>
                      <span class="badge ${fd.severity === "high" ? "bad" : (fd.severity === "warn" ? "warn" : (fd.severity === "ok" ? "ok" : "info"))}">${esc(fd.category)}</span>
                    </div>
                    <div class="sub-hint">${esc(fd.action)}</div>
                  </div>`).join("")}
              </div>` : ""}
          </div>
        </div>
      </div>`;
  }

  function bind(ctx) {
    const { currentOrder: c, uiState, liveBackend, saveOrderPatch, doOrderAction, openPiModal, rerender, toast } = ctx;
    const s1 = c.stage1_sourcing;

    function syncInputs(saveAndOpen) {
      const margin_pct = Math.min(80, Math.max(2, Number(document.getElementById("prcMargin")?.value) || 22));
      const fx_rate = Math.max(1, Number(document.getElementById("prcFx")?.value) || 7.2);
      const port_fee_cny = Math.max(0, Number(document.getElementById("prcPort")?.value) || 0);
      const tax_rebate_pct = Math.max(0, Math.min(17, Number(document.getElementById("prcRebate")?.value ?? 13)));
      c.workflow = { ...(c.workflow || {}), margin_pct, fx_rate, port_fee_cny };
      c.fulfillment = { ...(c.fulfillment || {}), tax_rebate_pct };
      const fin = window.DashboardView.calcOrderFinancials(c);
      c.order_value_usd = fin.revenueUsd;
      if (saveAndOpen) {
        saveOrderPatch(c.case_id, { margin_pct, fx_rate, port_fee_cny, order_value_usd: fin.revenueUsd, fulfillment: { tax_rebate_pct } });
        openPiModal(c.case_id, "QT");
      } else rerender();
    }

    ["prcMargin", "prcFx", "prcPort", "prcRebate"].forEach(id => document.getElementById(id)?.addEventListener("change", () => syncInputs(false)));
    document.getElementById("savePricingBtn")?.addEventListener("click", () => syncInputs(true));
    document.getElementById("s1ClaimPoolBtn")?.addEventListener("click", () => doOrderAction(c.case_id, "claim_order", {}));
    document.getElementById("s1ConvertOrderBtn")?.addEventListener("click", () => doOrderAction(c.case_id, "convert_to_order", { trigger: "客户回签 PI / L/C 确认" }));
    document.getElementById("s1ToggleLostBtn")?.addEventListener("click", () => { uiState.showLostForm = !uiState.showLostForm; rerender(); });
    document.getElementById("s1ConfirmLostBtn")?.addEventListener("click", () => {
      const rsn = document.getElementById("s1LostReasonSel")?.value || "价格偏高";
      const note = (document.getElementById("s1LostNoteInp")?.value || "").trim();
      uiState.showLostForm = false;
      doOrderAction(c.case_id, "mark_lost", { lost_reason: rsn, lost_note: note });
    });
    document.getElementById("s1ReopenInqBtn")?.addEventListener("click", () => doOrderAction(c.case_id, "reopen_inquiry", {}));
    document.getElementById("s1ConfirmLostMgrBtn")?.addEventListener("click", () => doOrderAction(c.case_id, "confirm_lost", {}));
    document.getElementById("s1ApproveOfferBtn")?.addEventListener("click", () => doOrderAction(c.case_id, "approve_offer", { supplier_idx: c.workflow?.selected_supplier_idx ?? 0, note: "采购经理比价审定通过" }));
    document.getElementById("s1RejectOfferIntBtn")?.addEventListener("click", () => doOrderAction(c.case_id, "reject_offer_internal", { reason: "缺少备选厂比价或单价偏高，请补充第二家工厂报价后再提审" }));
    document.getElementById("s1ReqQuoteApprBtn")?.addEventListener("click", () => doOrderAction(c.case_id, "request_quote_approval", { reason: `申请签发正式盖章 PI（当前毛利 ${c.workflow?.margin_pct || 22}%）` }));
    document.getElementById("s1ApproveQuoteBtn")?.addEventListener("click", () => doOrderAction(c.case_id, "approve_quote", { note: "业务经理复核通过，准予签发正式 PI" }));
    document.getElementById("s1RejectQuoteBtn")?.addEventListener("click", () => doOrderAction(c.case_id, "reject_quote", { reason: "毛利偏低，建议先推阶梯报价方案再复审" }));
    document.getElementById("dispatchUrgentBtn")?.addEventListener("click", () => doOrderAction(c.case_id, "dispatch_sourcing", { urgency: "urgent", note: "客户催促今日内确认底价与交期" }));
    document.getElementById("rejectOfferBtn")?.addEventListener("click", () => doOrderAction(c.case_id, "reject_offer", { reason: "目标客户心理价低 5%，请采购重新开发备选厂议价" }));

    document.querySelectorAll(".sup-radio").forEach(r => r.addEventListener("change", () => doOrderAction(c.case_id, "select_offer", { supplier_idx: Number(r.dataset.sidx) })));
    document.querySelectorAll("[data-hold-sku]").forEach(b => b.addEventListener("click", () => doOrderAction(c.case_id, "toggle_not_procured", { model: b.dataset.holdSku })));

    document.getElementById("submitNewOfferBtn")?.addEventListener("click", () => {
      const sup = (document.getElementById("newSupName")?.value || "").trim();
      const prc = Number(document.getElementById("newSupPrice")?.value || 0);
      const moq = Number(document.getElementById("newSupMoq")?.value || 100);
      const lead = Number(document.getElementById("newSupLead")?.value || 18);
      if (!sup || prc <= 0) return toast(tr("请填写工厂名称与有效人民币单价", "Enter supplier name and valid CNY price"));
      uiState.offerDraft = null;
      uiState.parsedQuoteWarnings = null;
      doOrderAction(c.case_id, "submit_offer", {
        supplier_alias: sup, unit_price_cny: prc, moq, lead_time_days: lead,
        carton_l_cm: Number(document.getElementById("newSupL")?.value || 0),
        carton_w_cm: Number(document.getElementById("newSupW")?.value || 0),
        carton_h_cm: Number(document.getElementById("newSupH")?.value || 0),
        carton_kg: Number(document.getElementById("newSupKg")?.value || 0),
        pcs_per_carton: Number(document.getElementById("newSupPpc")?.value || 0),
      });
    });

    document.getElementById("s1GenFactoryRfqBtn")?.addEventListener("click", async () => {
      if (uiState.factoryRfqBusy) return;
      uiState.factoryRfqBusy = true; rerender();
      try {
        const r = await fetch(`/api/orders/${encodeURIComponent(c.case_id)}/ai-factory-rfq`, { method: "POST", headers: ctx.hdrs(), body: "{}" });
        const d = await r.json();
        uiState.factoryRfqBusy = false;
        if (!r.ok) { toast(d.detail || tr("生成失败", "Failed")); rerender(); return; }
        uiState.factoryRfq = d;
        uiState.factoryRfqStream = "";
        rerender();
        if (window.AiDemoStudio?.streamText) {
          await window.AiDemoStudio.streamText(d.rfq_text_zh, txt => {
            uiState.factoryRfqStream = txt;
            const el = document.getElementById("s1FactoryRfqTxt");
            if (el) el.value = txt;
          });
        } else {
          uiState.factoryRfqStream = d.rfq_text_zh;
          rerender();
        }
        toast(tr("已生成脱敏工厂询价单", "Factory RFQ ready"));
      } catch {
        uiState.factoryRfqBusy = false;
        toast(tr("网络繁忙，请重试", "Request failed"));
        rerender();
      }
    });
    document.getElementById("s1CopyFactoryRfqBtn")?.addEventListener("click", async () => {
      const txt = document.getElementById("s1FactoryRfqTxt")?.value || uiState.factoryRfq?.rfq_text_zh || "";
      try { await navigator.clipboard.writeText(txt); } catch {}
      toast(tr("已复制脱敏询价单，可直接粘贴发给工厂", "Copied sanitized RFQ"));
    });
    document.getElementById("s1CloseFactoryRfqBtn")?.addEventListener("click", () => { uiState.factoryRfq = null; uiState.factoryRfqStream = null; rerender(); });

    document.getElementById("s1ToggleParseQuoteBtn")?.addEventListener("click", () => { uiState.showQuoteParser = !uiState.showQuoteParser; rerender(); });
    document.getElementById("s1SampleFactoryQuoteBtn")?.addEventListener("click", () => {
      const samples = {
        "valve-de-2026": "【温州精工阀门制造厂】陈经理你好，DN80 316法兰球阀大货实价450元/台不含税，开13%增值税专票另加8个点，起订50台，定金后16天交货，出口纸箱60*45*42cm一箱装2台毛重38kg，不含进仓运费。",
        "bottle-es-2026": "【武义恒泰不锈钢杯业】500ml双层316真空保温杯报26.5元/只不含税，开13%专票加8个点，起订1000只，交期18天，外箱52*42*28cm每箱24只毛重10.5kg，包送义乌/上海仓。",
        "power-us-2026": "【东莞瑞能锂电科技】1024Wh美规便携储能主机报1650元/台不含税（含UL2743与UN38.3危包箱），13%专票加9个点，MOQ 50台，交期20天，48*34*36cm一箱1台毛重16.5kg。",
      };
      uiState.rawFactoryQuoteText = samples[c.case_id] || samples["valve-de-2026"];
      const el = document.getElementById("s1RawFactoryQuoteInp");
      if (el) el.value = uiState.rawFactoryQuoteText;
    });
    document.getElementById("s1RunParseQuoteBtn")?.addEventListener("click", async () => {
      if (uiState.parseQuoteBusy) return;
      const raw = (document.getElementById("s1RawFactoryQuoteInp")?.value || "").trim();
      if (!raw) return toast(tr("请先粘贴工厂报价内容", "Paste factory quote text first"));
      uiState.rawFactoryQuoteText = raw;
      uiState.parseQuoteBusy = true; rerender();
      try {
        const r = await fetch(`/api/orders/${encodeURIComponent(c.case_id)}/ai-parse-supplier-quote`, {
          method: "POST", headers: ctx.hdrs(), body: JSON.stringify({ raw_text: raw }),
        });
        const d = await r.json();
        uiState.parseQuoteBusy = false;
        if (!r.ok) { toast(d.detail || tr("拆解失败", "Parse failed")); rerender(); return; }
        uiState.offerDraft = d;
        uiState.parsedQuoteWarnings = d.warnings || [];
        toast(tr(`已拆解并折算含税单价 ¥${d.unit_price_cny}`, `Extracted VAT-incl. ¥${d.unit_price_cny}`));
        rerender();
      } catch {
        uiState.parseQuoteBusy = false;
        toast(tr("拆解请求失败，请重试", "Parse failed"));
        rerender();
      }
    });

    document.getElementById("s1RunNegAdviseBtn")?.addEventListener("click", async () => {
      if (uiState.negAdviseBusy) return;
      uiState.negAdviseBusy = true; rerender();
      const draftSup = (document.getElementById("newSupName")?.value || "").trim();
      const draftPrc = Number(document.getElementById("newSupPrice")?.value || 0);
      const bodyObj = draftPrc > 0 ? {
        candidate: {
          supplier_alias: draftSup || undefined,
          unit_price_cny: draftPrc,
          moq: Number(document.getElementById("newSupMoq")?.value || 50),
          lead_time_days: Number(document.getElementById("newSupLead")?.value || 18),
        },
      } : {};
      try {
        const r = await fetch(`/api/orders/${encodeURIComponent(c.case_id)}/ai-negotiation-advise`, {
          method: "POST", headers: ctx.hdrs(), body: JSON.stringify(bodyObj),
        });
        const d = await r.json();
        uiState.negAdviseBusy = false;
        if (!r.ok) { toast(d.detail || tr("评估失败", "Advisor failed")); rerender(); return; }
        uiState.negAdvise = d;
        uiState.negScriptStream = "";
        rerender();
        if (d.script_zh && window.AiDemoStudio?.streamText) {
          await window.AiDemoStudio.streamText(d.script_zh, txt => {
            uiState.negScriptStream = txt;
            const el = document.getElementById("s1NegScriptTxt");
            if (el) el.value = txt;
          });
        } else {
          uiState.negScriptStream = d.script_zh || "";
          rerender();
        }
      } catch {
        uiState.negAdviseBusy = false;
        toast(tr("议价评估失败，请重试", "Advisor failed"));
        rerender();
      }
    });
    document.getElementById("s1CopyNegScriptBtn")?.addEventListener("click", async () => {
      const txt = document.getElementById("s1NegScriptTxt")?.value || uiState.negAdvise?.script_zh || "";
      try { await navigator.clipboard.writeText(txt); } catch {}
      toast(tr("已复制微信还价话术", "Counter-offer script copied"));
    });
    document.getElementById("s1CloseNegAdviseBtn")?.addEventListener("click", () => { uiState.negAdvise = null; uiState.negScriptStream = null; rerender(); });

    document.querySelectorAll("[data-s1-zoom]").forEach(img => img.addEventListener("click", () => ctx.openImageZoomModal(tr("产品参考大图", "Reference Image"), [img.dataset.s1Zoom])));
    document.querySelectorAll("[data-s1-mvis]").forEach(b => b.addEventListener("click", () => doOrderAction(c.case_id, "toggle_media_visibility", { media_id: b.dataset.s1Mvis })));
    document.querySelectorAll("[data-s1-mrm]").forEach(b => b.addEventListener("click", () => doOrderAction(c.case_id, "remove_inquiry_media", { media_id: b.dataset.s1Mrm })));
    const s1MediaInp = document.getElementById("s1AddMediaInp");
    s1MediaInp?.addEventListener("change", async () => {
      const files = Array.from(s1MediaInp.files || []);
      if (!files.length || !ctx.uploadMediaFiles) return;
      const uploaded = await ctx.uploadMediaFiles(files, window.TF_ROLES?.isProc(ctx.role) ? "factory_sample" : "inquiry");
      if (uploaded.length) doOrderAction(c.case_id, "add_inquiry_media", { items: uploaded });
    });

    document.getElementById("toggleRejBtn")?.addEventListener("click", () => { uiState.showRejected = !uiState.showRejected; rerender(); });
    document.getElementById("compDefaultBtn")?.addEventListener("click", () => { uiState.customCompliance = null; uiState.customComplianceQ = ""; rerender(); });
    document.getElementById("compRefusalBtn")?.addEventListener("click", () => { uiState.customCompliance = s1.compliance_refusal_demo; uiState.customComplianceQ = s1.compliance_refusal_demo.question; rerender(); });
    document.getElementById("compRunBtn")?.addEventListener("click", async () => {
      const q = (document.getElementById("compQInput")?.value || "").trim();
      if (!q) return;
      const mySeq = ++reqSeq;
      if (liveBackend) {
        const r = await fetch(`/api/cases/${c.case_id}/compliance`, { method: "POST", headers: ctx.hdrs(), body: JSON.stringify({ question: q }) });
        if (mySeq !== reqSeq) return;
        uiState.customCompliance = await r.json();
      } else uiState.customCompliance = { question: q, status: "refused", citations: [], answer: "" };
      uiState.customComplianceQ = q;
      rerender();
    });

    if (liveBackend && !uiState.quoteVersionsLoaded && !window.TF_ROLES?.isProc(ctx.role)) {
      uiState.quoteVersionsLoaded = true;
      fetch(`/api/orders/${c.case_id}/quote-versions`, { headers: ctx.hdrs() })
        .then(r => r.ok ? r.json() : { versions: [] })
        .then(d => { uiState.quoteVersions = d.versions || []; rerender(); })
        .catch(() => {});
    }
    document.getElementById("saveQuoteVerBtn")?.addEventListener("click", async () => {
      const r = await fetch(`/api/orders/${c.case_id}/quote-versions`, {
        method: "POST", headers: ctx.hdrs(),
        body: JSON.stringify({ note: `${tr("毛利", "Margin")} ${c.workflow?.margin_pct || 22}% · FX ${c.workflow?.fx_rate || 7.2}` }),
      });
      const d = await r.json();
      if (!r.ok) return toast(d.detail || "Failed");
      uiState.quoteVersions = d.versions || [];
      toast(tr(`已留存报价快照 V${d.version?.version_no || ""}`, `Saved Quote V${d.version?.version_no || ""}`));
      rerender();
    });
    document.getElementById("runDocVerifyBtn")?.addEventListener("click", async () => {
      const r = await fetch(`/api/orders/${c.case_id}/verify-docs`, { headers: ctx.hdrs() });
      const d = await r.json();
      if (!r.ok) return toast(d.detail || "Failed");
      uiState.docCheck = d; rerender();
    });
    document.getElementById("runAiAuditBtn")?.addEventListener("click", async () => {
      uiState.aiAuditLoading = true; rerender();
      try {
        let d = null;
        if (window.AiDemoStudio?.shouldUseDemo(ctx.adminData?.ai_settings, ctx.session?.user?.tenant_id)) {
          d = await window.AiDemoStudio.auditOrder(c, ctx.role);
        } else {
          const r = await fetch(`/api/orders/${c.case_id}/ai-audit`, { method: "POST", headers: ctx.hdrs(), body: "{}" });
          const res = await r.json();
          if (!r.ok) { uiState.aiAuditLoading = false; toast(res.detail || tr("核查请求失败，请重试", "Check failed")); rerender(); return; }
          d = res;
        }
        uiState.aiAuditLoading = false;
        uiState.aiAudit = d;
        toast(tr("五维 AI 核查完成", "5-axis AI check complete"));
        rerender();
      } catch {
        uiState.aiAuditLoading = false;
        toast(tr("核查请求失败，请重试", "Check failed, please retry"));
        rerender();
      }
    });
    document.getElementById("exportOrderXlsxBtn")?.addEventListener("click", () => ctx.exportOrderXlsx(c.case_id));
  }

  return { render, bind };
})();
