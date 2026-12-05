/* 环节 4：外贸收付汇闭环、总经理工厂预付款审批门禁、6 节点排产质检与整单安全回退 */
window.Stage4FulfillView = (() => {
  const esc = s => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const PROD_STEPS = [
    ["placed", "1. 下达排产", "1. Placed"],
    ["scheduled", "2. 备料排期", "2. Scheduled"],
    ["sampling", "3. 产前封样", "3. Sampling"],
    ["batch", "4. 大货组装", "4. Batch Prod"],
    ["qc", "5. 第三方验货", "5. QC Inspect"],
    ["packed", "6. 完箱入仓", "6. Packed"],
  ];

  function render(ctx) {
    const { currentOrder: c, role } = ctx;
    const f = c.fulfillment || {};
    const fin = window.DashboardView.calcOrderFinancials(c);
    const curProd = f.production_stage || "placed";
    const prodIdx = PROD_STEPS.findIndex(x => x[0] === curProd);
    const canApprovePay = role === "ceo" || role === "finance";
    const supPrepay = Number(f.supplier_prepay_cny || Math.round(fin.goodsCny * 0.30));
    const supBalance = Number(f.supplier_balance_cny || Math.max(0, Math.round(fin.goodsCny - supPrepay)));
    const taxRebate = Number(f.tax_rebate_cny || fin.rebateCny || 0);

    return `
      <div class="split-6-6">
        <div class="panel-card">
          <div class="card-head">
            <h3>${tr("收付款进度", "Payments")}</h3>
            ${!fin.isolated ? `<button class="btn danger sm" id="rollbackOrderBtn">${icon("rotateCcw", 13)} ${tr("回退状态", "Rollback")}</button>` : ""}
          </div>

          <div style="display:grid;gap:10px">
            ${fin.isolated && f.balance_status === "paid" ? `<div class="callout ok">${tr("财务已核销尾款 · 准予放单", "Balance Cleared · Release Ready")}</div>` : ""}
            <div class="subtle-box" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
              <div>
                <strong>${tr("30% 客户定金", "30% Deposit")}</strong>
                <div class="sub-hint">${fin.isolated ? tr("金额已隐藏", "Hidden") : `${fin.currency} ${Number(f.deposit_usd || 0).toLocaleString()}`} · ${esc(f.deposit_ref || tr("待入账", "Pending"))}</div>
              </div>
              <div class="chip-row">
                <span class="badge ${f.deposit_status === "paid" ? "ok" : "warn"}">${f.deposit_status === "paid" ? tr("已到账", "Paid") : tr("待收款", "Unpaid")}</span>
                ${!fin.isolated && f.deposit_status !== "paid" ? `<button class="btn primary sm" id="verifyDepBtn">${tr("确认到账", "Verify")}</button>` : ""}
              </div>
            </div>

            ${f.service_type !== "freight" ? `
            <div class="subtle-box" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
              <div>
                <strong>${tr("30% 工厂预付", "30% Factory Prepay")}</strong>
                <div class="sub-hint">¥${supPrepay.toLocaleString()}</div>
              </div>
              <div class="chip-row">
                <span class="badge ${f.supplier_prepay_status === "disbursed" ? "ok" : (f.supplier_prepay_status === "awaiting_ceo_approval" ? "warn" : "neutral")}">${f.supplier_prepay_status === "disbursed" ? tr("已放款", "Paid") : (f.supplier_prepay_status === "awaiting_ceo_approval" ? tr("待审批", "Pending Approval") : tr("未申请", "Not Requested"))}</span>
                ${f.supplier_prepay_status === "pending" ? `<button class="btn sm" id="reqPrepayBtn">${tr("申请付款", "Request")}</button>` : ""}
                ${f.supplier_prepay_status !== "disbursed" && canApprovePay ? `<button class="btn primary sm" id="ceoDisburseBtn">${tr("批准放款", "Approve")}</button>` : ""}
              </div>
            </div>` : ""}

            <div class="subtle-box" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
              <div>
                <strong>${tr("70% 出货尾款", "70% Balance")}</strong>
                <div class="sub-hint">${fin.isolated ? tr("金额已隐藏", "Hidden") : `${fin.currency} ${Number(f.balance_usd || 0).toLocaleString()}`} · ${esc(f.balance_ref || tr("待入账", "Pending"))}</div>
              </div>
              <div class="chip-row">
                <span class="badge ${f.balance_status === "paid" ? "ok" : "bad"}">${f.balance_status === "paid" ? tr("已结清", "Cleared") : tr("未结清", "Unpaid")}</span>
                ${!fin.isolated && f.balance_status !== "paid" ? `<button class="btn primary sm" id="verifyBalBtn">${tr("确认到账", "Verify")}</button>` : ""}
              </div>
            </div>

            ${f.service_type !== "freight" ? `
            <div class="subtle-box" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
              <div>
                <strong>${tr("70% 工厂尾款", "70% Factory Balance")}</strong>
                <div class="sub-hint">¥${supBalance.toLocaleString()}</div>
              </div>
              <div class="chip-row">
                <span class="badge ${f.supplier_balance_status === "disbursed" ? "ok" : "neutral"}">${f.supplier_balance_status === "disbursed" ? tr("已结清", "Paid") : tr("待结算", "Pending")}</span>
                ${f.supplier_balance_status !== "disbursed" && canApprovePay ? `<button class="btn primary sm" id="disburseSupBalBtn">${tr("结清工厂尾款", "Pay Balance")}</button>` : ""}
              </div>
            </div>

            ${!fin.isolated && taxRebate > 0 ? `
            <div class="subtle-box" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
              <div>
                <strong>${tr("出口退税到账", "Export Tax Rebate")}</strong>
                <div class="sub-hint">+¥${taxRebate.toLocaleString()} (${f.tax_rebate_pct ?? 13}%)</div>
              </div>
              <div class="chip-row">
                <span class="badge ${f.tax_rebate_status === "received" ? "ok" : "neutral"}">${f.tax_rebate_status === "received" ? tr("已入账", "Received") : tr("待退税", "Pending")}</span>
                ${f.tax_rebate_status !== "received" && canApprovePay ? `<button class="btn sm" id="receiveRebateBtn">${tr("登记到账", "Record")}</button>` : ""}
              </div>
            </div>` : ""}` : ""}
          </div>
        </div>

        <div class="panel-card">
          <div class="card-head">
            <h3>${f.service_type === "freight" ? tr("订舱安排", "Freight Booking") : tr("生产与验货", "Production & QC")}</h3>
          </div>

          ${f.service_type === "freight" ? `<div class="callout ok">${tr("纯海运单无需排产，请前往「装柜出运」安排订舱。", "No factory production needed. Continue to Shipping.")}</div>` : `
            <div class="step-track prod-grid">
              ${PROD_STEPS.map(([code, zh, en], idx) => `<button class="step-pill ${idx < prodIdx ? "done" : (idx === prodIdx ? "current" : "")}" data-prod-step="${code}">${esc(tr(zh, en))}</button>`).join("")}
            </div>
            <div>
              <label class="field-lbl">${tr("验货与打托记录", "QC & Packing Notes")}</label>
              <textarea id="qcNoteInp" class="textarea-inline full-w" rows="3" placeholder="${tr("记录验货结果与装托情况…", "Inspection & palletizing notes…")}">${esc(tAuto(f.qc_note || ""))}</textarea>
            </div>
            <div class="chip-row">
              ${(window.TF_ROLES?.isProc(role) || role === "ceo") ? `<button class="btn primary sm" id="nextProdBtn">${tr("推进进度", "Advance Stage")}</button>` : `<span class="sub-hint">${tr("由采购或管理员更新生产进度", "Updated by Buyer or Admin")}</span>`}
            </div>`}
        </div>
      </div>`;
  }

  function bind(ctx) {
    const { currentOrder: c, doOrderAction } = ctx;
    const f = c.fulfillment || {};
    document.getElementById("verifyDepBtn")?.addEventListener("click", () => doOrderAction(c.case_id, "verify_deposit", { phase: "deposit" }));
    document.getElementById("verifyBalBtn")?.addEventListener("click", () => doOrderAction(c.case_id, "verify_deposit", { phase: "balance" }));
    document.getElementById("reqPrepayBtn")?.addEventListener("click", () => doOrderAction(c.case_id, "request_prepay", {}));
    document.getElementById("ceoDisburseBtn")?.addEventListener("click", () => doOrderAction(c.case_id, "disburse_prepay", {}));
    document.getElementById("disburseSupBalBtn")?.addEventListener("click", () => doOrderAction(c.case_id, "disburse_supplier_balance", {}));
    document.getElementById("receiveRebateBtn")?.addEventListener("click", () => doOrderAction(c.case_id, "receive_tax_rebate", {}));
    document.getElementById("rollbackOrderBtn")?.addEventListener("click", () => doOrderAction(c.case_id, "rollback_order", {}));

    const getNote = () => (document.getElementById("qcNoteInp")?.value || "").trim();
    document.querySelectorAll("[data-prod-step]").forEach(b => {
      b.addEventListener("click", () => doOrderAction(c.case_id, "advance_production", { stage: b.dataset.prodStep, qc_note: getNote() }));
    });
    document.getElementById("nextProdBtn")?.addEventListener("click", () => {
      const codes = PROD_STEPS.map(x => x[0]);
      const next = codes[Math.min(codes.length - 1, codes.indexOf(f.production_stage || "placed") + 1)];
      doOrderAction(c.case_id, "advance_production", { stage: next, qc_note: getNote() });
    });
  }

  return { render, bind };
})();
