/* 收付款对账与新建订单表单 */
window.FinanceView = (() => {
  const esc = s => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  function renderFinance(ctx) {
    const { financeData, adminData } = ctx;
    const d = financeData || { wallets: [], slips: [], net_summary: [], profit_isolated: false };
    const cs = adminData?.company_settings || {};
    const hasBank = !d.profit_isolated && !!(cs.bank_name || cs.usd_account || cs.eur_account);
    return `
      <div class="page-head">
        <h1>${t("navFinance")}</h1>
      </div>

      ${d.profit_isolated ? `<div class="callout info">${icon("lock", 15)} ${tr("当前账号仅可查看人民币结算账户", "CNY operating account view")}</div>` : ""}

      <div class="grid-3">
        ${(d.wallets || []).map(w => `
          <div class="kpi-card">
            <div class="kpi-label"><span>${esc(tr(w.name_zh, w.name_en))}</span><span class="badge neutral">${esc(w.currency)}</span></div>
            <div class="kpi-num">${w.currency === "CNY" ? "¥" : (w.currency === "EUR" ? "€" : "\$")}${Number(w.balance).toLocaleString(undefined, { minimumFractionDigits: 2 })}</div>
          </div>`).join("")}
      </div>

      ${hasBank ? `
      <div class="panel-card" id="companyBankCard">
        <div class="card-head">
          <h3 style="display:inline-flex;align-items:center;gap:6px">${icon("building", 15)} ${tr("企业外币收汇账户", "Foreign Currency Wire Accounts")}</h3>
          <div class="chip-row">
            ${cs.usd_account ? `<button class="btn sm" id="copyUsdBankBtn" type="button">${icon("copy", 13)} ${tr("复制 USD 资料", "Copy USD")}</button>` : ""}
            ${cs.eur_account ? `<button class="btn sm" id="copyEurBankBtn" type="button">${icon("copy", 13)} ${tr("复制 EUR 资料", "Copy EUR")}</button>` : ""}
            <button class="btn primary sm" id="copyAllBankBtn" type="button">${icon("copy", 13)} ${tr("复制全部电汇信息", "Copy Full Wire Info")}</button>
          </div>
        </div>
        <div class="bank-copy-grid">
          <div class="bank-copy-item"><span class="bk-lbl">${tr("收款人 Beneficiary", "Beneficiary")}</span><span class="bk-val">${esc(cs.beneficiary_name || cs.company_name_en || "—")}</span></div>
          <div class="bank-copy-item"><span class="bk-lbl">${tr("开户行 Bank", "Bank Name")}</span><span class="bk-val">${esc(cs.bank_name || "—")}</span></div>
          <div class="bank-copy-item"><span class="bk-lbl">SWIFT / BIC</span><span class="bk-val">${esc(cs.swift_code || "—")}</span></div>
          <div class="bank-copy-item"><span class="bk-lbl">${tr("美元账户 USD", "USD Account")}</span><span class="bk-val">${esc(cs.usd_account || "—")}</span></div>
          <div class="bank-copy-item"><span class="bk-lbl">${tr("欧元账户 EUR", "EUR Account")}</span><span class="bk-val">${esc(cs.eur_account || "—")}</span></div>
        </div>
      </div>` : ""}

      ${!d.profit_isolated ? `
      <div class="panel-card">
        <div class="card-head">
          <h3>${tr("水单对账", "Bank Slips")}</h3>
          <div class="chip-row">
            <span class="badge ok">${(d.slips || []).filter(s => s.status === "unmatched").length} ${tr("笔待认领", "Pending")}</span>
            <button class="btn sm" id="toggleCsvImportBtn" type="button">${icon("upload", 13)} ${tr("导入银行 CSV", "Import CSV")}</button>
          </div>
        </div>
        ${ctx.dashState?.showSlipCsv ? `
          <div class="subtle-box" style="display:grid;gap:8px">
            <div class="card-head">
              <strong style="font-size:12.5px">${tr("批量导入银行流水 CSV", "Bulk Import Bank Statement CSV")}</strong>
              ${ctx.session?.user?.tenant_id === "ten-default" ? `<button class="btn sm ghost" id="fillSampleCsvBtn" type="button">${tr("填入示例流水", "Sample CSV")}</button>` : ""}
            </div>
            <textarea id="bankCsvText" class="textarea-inline full-w" rows="3" placeholder="slip_id,txn_date,payer_name,currency,amount,reference">${esc(ctx.dashState.slipCsvText || "")}</textarea>
            <div style="display:flex;justify-content:flex-end;gap:8px">
              <button class="btn primary sm" id="runImportCsvBtn" type="button">${tr("解析并匹配水单", "Import & Match")}</button>
            </div>
          </div>` : ""}
        <div style="overflow-x:auto">
          <table class="data-table">
            <thead>
              <tr>
                <th>${tr("水单 / 日期", "Slip / Date")}</th>
                <th>${tr("汇款方 / 附言", "Payer & Reference")}</th>
                <th>${tr("金额", "Amount")}</th>
                <th>${tr("匹配建议", "Match")}</th>
                <th>${tr("操作", "Action")}</th>
              </tr>
            </thead>
            <tbody>
              ${(d.slips || []).map(s => {
                const top = (s.recommendations || [])[0];
                return `<tr>
                  <td><strong>${esc(s.slip_id)}</strong><div class="sub-hint">${esc(s.txn_date)}</div></td>
                  <td><strong>${esc(s.payer_name)}</strong><div class="sub-hint">${esc(s.reference)}</div></td>
                  <td><strong>${esc(s.currency)} ${Number(s.amount).toLocaleString()}</strong></td>
                  <td>
                    ${s.status === "matched" ? `<span class="badge ok">${icon("check", 13)} ${esc(s.matched_order_id)} (${esc(s.matched_phase)})</span>` : (top ? `
                      <div><span class="badge ${top.score >= 85 ? "ok" : "info"}">${top.score}%</span> <strong>${esc(top.order_id)}</strong> · ${esc(tr(top.phase_zh, top.phase_en))}</div>
                      <div class="sub-hint">${esc((top.reasons || []).map(r => tAuto(r)).join(" · "))}</div>` : `<span class="badge neutral">${tr("暂无匹配", "No match")}</span>`)}
                  </td>
                  <td>
                    ${s.status === "unmatched" && top ? `<button class="btn primary sm" data-verify-slip="${esc(s.slip_id)}" data-order="${esc(top.order_id)}" data-phase="${esc(top.phase)}">${tr("确认入账", "Verify")}</button>` : `<span class="sub-hint">—</span>`}
                  </td>
                </tr>`;
              }).join("")}
            </tbody>
          </table>
        </div>
      </div>

      <div class="panel-card">
        <div class="card-head"><h3>${tr("收支汇总", "Cashflow")}</h3></div>
        <div class="table-scroll">
          <table class="data-table">
            <thead><tr><th>${tr("订单", "Order")}</th><th>${tr("已收汇", "Received")}</th><th>${tr("已付工厂", "Paid Out")}</th><th>${tr("净现金流 (CNY)", "Net (CNY)")}</th></tr></thead>
            <tbody>
              ${(d.net_summary || []).map(n => `<tr><td><strong>${esc(n.case_id)}</strong> · ${esc(tOrderTitle({ case_id: n.case_id, title: n.title }))}</td><td>${esc(n.currency)} ${Number(n.confirmed_in).toLocaleString()}</td><td>¥${Number(n.disbursed_cny).toLocaleString()}</td><td style="font-weight:700;color:${n.net_cash_cny >= 0 ? "var(--ok)" : "var(--warn)"}">¥${Number(n.net_cash_cny).toLocaleString()}</td></tr>`).join("")}
            </tbody>
          </table>
        </div>
      </div>` : ""}`;
  }

  function bindFinance(ctx) {
    const cs = ctx.adminData?.company_settings || {};
    const copyText = async (txt, msg) => {
      try { await navigator.clipboard.writeText(txt); } catch {}
      ctx.toast(msg);
    };
    const wireLines = cur => {
      const lines = [
        `Beneficiary: ${cs.beneficiary_name || cs.company_name_en || ""}`,
        `Bank: ${cs.bank_name || ""}`,
        `SWIFT / BIC: ${cs.swift_code || ""}`,
      ];
      if (!cur || cur === "USD") lines.push(`USD Account: ${cs.usd_account || ""}`);
      if (!cur || cur === "EUR") lines.push(`EUR Account: ${cs.eur_account || ""}`);
      if (cs.address_en) lines.push(`Address: ${cs.address_en}`);
      return lines.join("\n");
    };
    document.getElementById("copyUsdBankBtn")?.addEventListener("click", () => copyText(wireLines("USD"), tr("已复制 USD 电汇收款资料", "USD wire details copied")));
    document.getElementById("copyEurBankBtn")?.addEventListener("click", () => copyText(wireLines("EUR"), tr("已复制 EUR 电汇收款资料", "EUR wire details copied")));
    document.getElementById("copyAllBankBtn")?.addEventListener("click", () => copyText(wireLines(""), tr("已复制全部外币电汇收款资料", "Full wire details copied")));
    document.querySelectorAll("[data-verify-slip]").forEach(btn => {
      btn.addEventListener("click", () => ctx.verifySlip(btn.dataset.verifySlip, btn.dataset.order, btn.dataset.phase));
    });
    document.getElementById("toggleCsvImportBtn")?.addEventListener("click", () => {
      ctx.dashState.showSlipCsv = !ctx.dashState.showSlipCsv; ctx.rerender();
    });
    document.getElementById("fillSampleCsvBtn")?.addEventListener("click", () => {
      ctx.dashState.slipCsvText = "slip_id,txn_date,payer_name,currency,amount,reference\nSLIP-CSV-901,2026-12-02,NordValve GmbH,USD,29989.40,Balance payment for valve-de-2026\nSLIP-CSV-902,2026-12-02,CasaVerde Home SL,EUR,39213.30,70% balance bottle-es-2026";
      ctx.rerender();
    });
    document.getElementById("bankCsvText")?.addEventListener("input", e => { ctx.dashState.slipCsvText = e.target.value; });
    document.getElementById("runImportCsvBtn")?.addEventListener("click", () => {
      const txt = (document.getElementById("bankCsvText")?.value || "").trim();
      if (txt) ctx.importBankCsv(txt);
    });
  }

  function renderOrderModal(modalState) {
    const svc = modalState.serviceType || "full_agent";
    const skus = modalState.skus || [];
    const media = modalState.inquiry_media || [];
    const isCeo = modalState.role === "ceo";
    const showCost = isCeo && !!modalState.showCostFields;
    const stdItems = (modalState.standardCatalog || []).filter(x => x.active !== false && !x.expired);
    const chk = modalState.inquiryCheck || null;
    const imgCnt = media.filter(m => m.kind === "image").length;
    const vidCnt = media.filter(m => m.kind === "video").length;
    const docCnt = media.filter(m => m.kind === "doc").length;
    const fmtSize = b => b >= 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round((b || 0) / 1024))} KB`;

    return `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
        <div class="chip-row">
          <button type="button" class="preset-chip ${svc === "full_agent" ? "active" : ""}" data-svc="full_agent">${tr("成品寻源代采", "Product Sourcing")}</button>
          <button type="button" class="preset-chip ${svc === "freight" ? "active" : ""}" data-svc="freight">${tr("纯海运订舱", "Freight Only")}</button>
        </div>
        ${modalState.isDemoTenant ? `
          <div class="chip-row">
            <button type="button" class="btn sm ghost" id="noSampleInqBtn">${tr("载入邮件示例", "Sample RFQ")}</button>
            ${isCeo ? `<button type="button" class="btn sm ghost" id="noDemoFillBtn">${tr("载入整单示例", "Sample Order")}</button>` : ""}
          </div>` : ""}
      </div>

      <div class="inq-dropzone" id="inqDropZone">
        <div class="inq-drop-head">
          <strong style="font-size:13px">${tr("① 询盘附件与原始需求", "① Inquiry Brief & Attachments")}</strong>
          <div class="chip-row">
            <label class="btn sm primary" for="inqMediaFiles" style="cursor:pointer">${icon("upload", 13)} ${modalState.uploadingMedia ? tr("上传中…", "Uploading…") : tr("上传图/视频/文档", "Add Photos / Video / Docs")}</label>
            <input type="file" id="inqMediaFiles" multiple accept="image/*,video/*,.pdf,.docx,.xlsx,.csv,.eml,.txt,.md,.step,.stp,.dwg,.dxf,.zip" hidden />
          </div>
        </div>

        ${media.length ? `
          <div class="inq-media-grid">
            ${media.map((m, idx) => `
              <div class="inq-media-card">
                <div class="inq-media-thumb">
                  ${m.kind === "image" ? `<img src="${esc(m.url)}" alt="${esc(m.filename)}" data-zoom-url="${esc(m.url)}" />` : ""}
                  ${m.kind === "video" ? `<video src="${esc(m.url)}" controls preload="metadata"></video>` : ""}
                  ${m.kind === "doc" ? `<div class="inq-doc-badge">${icon("orders", 22)}<span>${esc((m.ext || ".DOC").replace(".", "").toUpperCase())}</span><span style="font-weight:400;opacity:0.75">${fmtSize(m.size_bytes)}</span></div>` : ""}
                </div>
                <div class="inq-media-meta">
                  <div class="inq-media-name" title="${esc(m.filename)}">${esc(m.filename)}</div>
                  <div class="inq-media-acts">
                    <button type="button" class="inq-vis-btn ${m.visible_to_procurement !== false ? "on" : ""}" data-toggle-mvis="${idx}" title="${tr("切换采购是否可见（含客户隐私的原件可设为仅内部）", "Toggle visibility for Procurement")}">${m.visible_to_procurement !== false ? tr("采购可见", "Buyer Visible") : tr("仅业务可见", "Sales Only")}</button>
                    <button type="button" class="pl-icon-btn danger" style="width:24px;height:24px" data-rm-media="${idx}" title="${tr("移除", "Remove")}">${icon("trash", 12)}</button>
                  </div>
                </div>
              </div>`).join("")}
          </div>` : ""}

        <textarea id="noRawInquiryTxt" class="textarea-inline full-w" rows="3" placeholder="${tr("粘贴买方邮件、规格要求，或在此按 Ctrl+V 粘贴截图…", "Paste buyer email, spec requirements, or Ctrl+V screenshots…")}">${esc(modalState.rawInquiry || "")}</textarea>

        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
          <span class="sub-hint">${modalState.aiSummary ? `<span style="color:var(--ok)">${icon("sparkles", 12)} ${esc(modalState.aiSummary)}</span>` : ""}</span>
          <div class="chip-row">
            <button type="button" class="btn sm" id="noRunCheckBtn">${icon("alert", 13)} ${tr("检查遗漏信息", "Check Missing Info")}</button>
            <button type="button" class="btn sm primary ${modalState.highlightParse ? "btn-pulse-guide" : ""}" id="noRunParseBtn" ${modalState.aiParsing ? "disabled" : ""}>${icon("sparkles", 13)} ${modalState.aiParsing ? tr("识别中…", "Extracting…") : tr("识别并填入表单", "Extract & Fill")}</button>
          </div>
        </div>

        ${chk ? `
          <div class="callout ${chk.level === "ready" ? "ok" : "warn"}" id="noInquiryCheckBox" style="display:grid;gap:7px">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
              <strong>${icon("sparkles", 13)} ${tr(`询盘信息完整度：${chk.completeness_score} 分 (${chk.passed_count}/${chk.total_checks})`, `Inquiry Completeness: ${chk.completeness_score}/100 (${chk.passed_count}/${chk.total_checks})`)}</strong>
              ${(chk.missing_items || []).length ? `<button type="button" class="btn sm" id="noCopyFollowupBtn">${icon("copy", 12)} ${tr("复制英文追问话术", "Copy English Follow-Up")}</button>` : `<span class="badge ok">${tr("要素完整 · 可直发采购", "Ready for Sourcing")}</span>`}
            </div>
            ${(chk.missing_items || []).length ? `
              <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;font-size:12px">
                <span class="sub-hint">${tr("建议向客户补问：", "Missing specs:")}</span>
                ${chk.missing_items.map(m => `<span class="badge warn">${esc(tr(m.label_zh, m.label_en))}</span>`).join("")}
              </div>` : ""}
          </div>` : ""}
      </div>

      <div style="display:grid;gap:10px">
        <strong style="font-size:13px">${tr("② 买方与贸易条款", "② Buyer & Trade Terms")}</strong>
        <div class="grid-3">
          <div><label class="field-lbl">${tr("单据标题", "Title")}</label><input id="noTitle" class="input-inline full-w" value="${esc(modalState.title || "")}" placeholder="${tr("如：西班牙 316 保温杯整柜出口", "e.g. Spain SS316 Flask FCL")}" /></div>
          <div><label class="field-lbl">${tr("买方名称（采购不可见）", "Buyer (Sales Only)")}</label><input id="noCust" class="input-inline full-w" value="${esc(modalState.customer_name || "")}" placeholder="${tr("如：CasaVerde Retail S.L.", "e.g. CasaVerde Retail S.L.")}" /></div>
          <div><label class="field-lbl">${tr("目的国 / 目的港", "Country / Port")}</label><div style="display:flex;gap:6px"><input id="noCountry" class="input-inline" style="width:48%" value="${esc(modalState.buyer_country || "")}" placeholder="${tr("德国 / EU", "Germany")}" /><input id="noPort" class="input-inline" style="width:52%" value="${esc(modalState.destination_port || "")}" placeholder="${tr("汉堡港", "Hamburg")}" /></div></div>
          <div><label class="field-lbl">${tr("贸易条款", "Incoterm")}</label><input id="noIncoterm" list="incotermPresets" class="input-inline full-w" value="${esc(modalState.incoterm || "FOB Ningbo")}" placeholder="FOB Ningbo / CIF Rotterdam" /><datalist id="incotermPresets"><option value="FOB Ningbo"><option value="FOB Shenzhen"><option value="CIF Rotterdam"><option value="CIF Hamburg"><option value="EXW Factory"><option value="DDP Door"></datalist></div>
          <div><label class="field-lbl">${tr("结算币种 / 交期(天)", "Currency / Lead Days")}</label><div style="display:flex;gap:6px"><select id="noCurrency" class="select-inline" style="width:48%"><option value="USD" ${modalState.currency === "USD" ? "selected" : ""}>USD</option><option value="EUR" ${modalState.currency === "EUR" ? "selected" : ""}>EUR</option></select><input id="noLead" type="number" class="input-inline" style="width:52%" value="${modalState.min_lead_days || 20}" title="${tr("期望交期(天)", "Days")}" /></div></div>
          <div><label class="field-lbl">${tr("目标价备注（采购不可见）", "Target Price (Sales Only)")}</label><input id="noTargetNote" class="input-inline full-w" value="${esc(modalState.client_target_note || "")}" placeholder="${tr("如：CIF €6.5/只以内（选填）", "e.g. Target under $6.5/pc")}" /></div>
        </div>
        <div>
          <label class="field-lbl">${tr("产品规格与包装要求（采购可见）", "Product & Packaging Specs (Visible to Procurement)")}</label>
          <textarea id="noReqText" class="textarea-inline full-w" rows="2" placeholder="${tr("材质标准、表面工艺、印刷、包装及认证要求…", "Material grade, finish, packaging & required certificates…")}">${esc(modalState.inquiry_requirements || "")}</textarea>
        </div>
      </div>

      ${svc === "full_agent" ? `
        <div style="display:grid;gap:9px">
          <div class="card-head">
            <strong style="font-size:13px">${tr("③ 商品明细", "③ Product Line Items")}</strong>
            <div class="chip-row">
              ${isCeo ? `
                <label style="display:inline-flex;align-items:center;gap:5px;font-size:12px;color:var(--muted);cursor:pointer">
                  <input type="checkbox" id="noToggleCostChk" ${showCost ? "checked" : ""} />
                  <span>${tr("直接填写工厂成本", "Enter Factory Cost Directly")}</span>
                </label>` : ""}
              <button type="button" class="btn sm" id="noAddSkuBtn">${icon("plus", 13)} ${tr("添加一款", "Add Item")}</button>
            </div>
          </div>

          ${stdItems.length ? `
            <div class="subtle-box" style="display:grid;gap:6px">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
                <span style="font-size:12px;font-weight:600">${tr("标准产品目录", "Standard Catalog")}</span>
              </div>
              <div class="chip-row">
                ${stdItems.map(it => `<button type="button" class="preset-chip" data-pick-std="${esc(it.sku_id)}">${icon("plus", 12)} ${esc(it.model)} · ${esc(tr(it.demand, it.name_en))} <span style="opacity:0.75">(¥${it.guide_price_cny} · ${tr("至", "exp")} ${esc(it.valid_until)})</span></button>`).join("")}
              </div>
            </div>` : ""}

          ${showCost ? `
            <div class="grid-3 subtle-box">
              <div><label class="field-lbl">${tr("供应商名称", "Supplier")}</label><input id="noSup" class="input-inline full-w" value="${esc(modalState.supplier_cn || "")}" placeholder="${tr("留空则由采购寻源", "Leave blank for sourcing")}" /></div>
              <div><label class="field-lbl">${tr("供应商简称（规格书清理用）", "Supplier Brand Name")}</label><input id="noBrand" class="input-inline full-w" value="${esc(modalState.brand_short || "")}" placeholder="Optional" /></div>
              <div><label class="field-lbl">${tr("目标毛利率 %", "Target Margin %")}</label><input id="noMargin" type="number" class="input-inline full-w" value="${modalState.margin_pct || 22}" /></div>
            </div>` : ""}

          <div class="inq-sku-list">
            ${skus.map((s, idx) => `
              <div class="inq-sku-card" data-sku-idx="${idx}">
                <div class="inq-sku-top">
                  <div class="pl-field"><label class="pl-flbl">${tr("型号 / 编号", "Model / Ref")}${s.std_sku_id ? ` <span class="badge ok" style="font-size:10px;padding:0 5px">${tr("标准品", "Catalog")}</span>` : ""}</label><input class="input-inline full-w sku-model" value="${esc(s.model || "")}" placeholder="e.g. FLK-750" ${s.std_sku_id ? "readonly" : ""} /></div>
                  <div class="pl-field"><label class="pl-flbl">${tr("品名与规格要求", "Product & Spec")}</label><input class="input-inline full-w sku-en" value="${esc(s.name_en || s.demand || "")}" placeholder="${tr("如：316 不锈钢保温杯 750ml 哑光黑", "e.g. SS316 Vacuum Flask 750ml Matte Black")}" /></div>
                  <div class="pl-field"><label class="pl-flbl">${tr("需求数量", "Qty")}</label><input type="number" min="1" class="input-inline full-w sku-qty" value="${s.qty || 100}" /></div>
                  <div class="pl-field"><label class="pl-flbl">${tr("单位", "Unit")}</label><input class="input-inline full-w sku-unit" value="${esc(s.unit_en || "PCS")}" placeholder="PCS" /></div>
                  ${skus.length > 1 ? `<button type="button" class="pl-icon-btn danger" data-rm-sku="${idx}" title="${tr("删除", "Remove")}">${icon("trash", 13)}</button>` : `<span></span>`}
                </div>
                ${s.std_sku_id ? `<div class="sub-hint" style="font-size:11.5px;color:var(--ok)">${icon("check", 12)} ${tr(`已绑定采购经理审定标准指导底价 ¥${s.unit_price_cny}（有效至 ${s.std_valid_until || "—"}），建单后可直接核算对外报价`, `Verified standard guide cost ¥${s.unit_price_cny} (valid until ${s.std_valid_until || "—"})`)}</div>` : ""}
                ${showCost && !s.std_sku_id ? `
                  <div class="inq-sku-cost">
                    <div class="pl-field"><label class="pl-flbl">${tr("参考成本 ¥", "Cost ¥")}</label><input type="number" min="0" class="input-inline full-w sku-cny" value="${s.unit_price_cny ?? 0}" placeholder="0=待采购报" /></div>
                    <div class="pl-field"><label class="pl-flbl">HS</label><input class="input-inline full-w sku-hs" value="${esc(s.hs_code || "")}" placeholder="8481.80" /></div>
                    <div class="pl-field"><label class="pl-flbl">${tr("只/箱", "Pcs/Ctn")}</label><input type="number" min="1" class="input-inline full-w sku-ppc" value="${s.pcs_per_carton || 1}" /></div>
                    <div class="pl-field"><label class="pl-flbl">${tr("箱长 cm", "L cm")}</label><input type="number" class="input-inline full-w sku-l" value="${s.carton_l_cm || 52}" /></div>
                    <div class="pl-field"><label class="pl-flbl">${tr("箱宽 cm", "W cm")}</label><input type="number" class="input-inline full-w sku-w" value="${s.carton_w_cm || 38}" /></div>
                    <div class="pl-field"><label class="pl-flbl">${tr("箱高 cm", "H cm")}</label><input type="number" class="input-inline full-w sku-h" value="${s.carton_h_cm || 34}" /></div>
                  </div>` : ""}
              </div>`).join("")}
          </div>
        </div>` : `
        <div class="subtle-box" style="display:grid;gap:8px">
          <strong>${tr("运费明细 (USD)", "Freight Lines (USD)")}</strong>
          <div class="grid-3">
            <div><label class="field-lbl">${tr("费用项目", "Item")}</label><input id="frtItem1" class="input-inline full-w" value="Ocean Freight 40HQ FCL" /></div>
            <div><label class="field-lbl">${tr("成本 USD", "Cost USD")}</label><input id="frtCost1" type="number" class="input-inline full-w" value="2350" /></div>
            <div><label class="field-lbl">${tr("客户报价 USD", "Sell USD")}</label><input id="frtSell1" type="number" class="input-inline full-w" value="2920" /></div>
          </div>
        </div>`}

      <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;padding-top:4px;border-top:1px solid var(--border)">
        <span class="sub-hint">${media.length ? tr(`已附 ${imgCnt} 图 · ${vidCnt} 视频 · ${docCnt} 文档`, `Attached: ${imgCnt} photos · ${vidCnt} videos · ${docCnt} docs`) : ""}</span>
        <button type="button" class="btn primary" id="noSubmitCreateBtn">${svc === "freight" ? tr("创建海运单", "Create Freight Order") : tr("提交询盘", "Submit Inquiry")}</button>
      </div>`;
  }

  return { renderFinance, bindFinance, renderOrderModal };
})();
